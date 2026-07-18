"""
Pharmacy and Doctor dashboard views.
Tenant staff log in here to manage orders and consults.
Real patient numbers are never exposed — alias shown throughout.
"""
import hashlib
import logging
import secrets

from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse, HttpResponse
from django.views import View
from django.views.decorators.http import require_POST
from django_ratelimit.decorators import ratelimit
from django.utils.decorators import method_decorator
from django.utils import timezone
from django.contrib import messages
from django.conf import settings

from tenants.models import PlatformUser
from orders.models import MedicationOrder, OrderStatusUpdate
from consults.models import ConsultSession
from whatsapp_bot.client import wa_client

logger = logging.getLogger(__name__)


def _broadcast_queue_update(queue_count: int, active_session_id=None):
    """Push a queue state update to all connected doctor WebSocket clients."""
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer
        from dashboard.consumers import QUEUE_GROUP
        channel_layer = get_channel_layer()
        if channel_layer:
            async_to_sync(channel_layer.group_send)(
                QUEUE_GROUP,
                {
                    "type": "queue.update",
                    "queue_count": queue_count,
                    "active_session_id": str(active_session_id) if active_session_id else None,
                },
            )
    except Exception:
        pass  # best-effort; polling fallback keeps the page working


# ------------------------------------------------------------------
# Auth helpers (simple session for platform users)
# ------------------------------------------------------------------

def _get_current_user(request) -> PlatformUser | None:
    token = request.COOKIES.get("platform_session")
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    # Store token_hash in Django's session for simplicity
    user_id = request.session.get(f"platform_user_{token_hash}")
    if not user_id:
        return None
    return PlatformUser.objects.filter(id=user_id, is_active=True).first()


def platform_user_required(role=None):
    def decorator(view_func):
        def wrapper(request, *args, **kwargs):
            user = _get_current_user(request)
            if not user:
                return redirect("platform_login")
            if role and user.role != role and not user.is_superadmin:
                return redirect("platform_login")
            request.platform_user = user
            return view_func(request, *args, **kwargs)
        return wrapper
    return decorator


# ------------------------------------------------------------------
# Login / Logout
# ------------------------------------------------------------------

STAFF_ROLES = {"pharmacy_staff", "pharmacist", "doctor"}

class PlatformLoginView(View):
    template = "dashboard/login.html"

    def get(self, request):
        if _get_current_user(request):
            return self._redirect_by_role(_get_current_user(request))
        return render(request, self.template)

    @method_decorator(ratelimit(key="ip", rate="10/m", block=True))
    def post(self, request):
        email    = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")
        user = PlatformUser.objects.filter(email=email, is_active=True).first()
        if not user or user.role not in STAFF_ROLES or not user.check_password(password):
            messages.error(request, "Invalid credentials.")
            return render(request, self.template)

        token = secrets.token_urlsafe(48)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        request.session[f"platform_user_{token_hash}"] = str(user.id)

        resp = self._redirect_by_role(user)
        resp.set_cookie("platform_session", token, max_age=8 * 3600,
                        httponly=True, samesite="Strict", secure=not settings.DEBUG)
        return resp

    def _redirect_by_role(self, user):
        if user.role == "doctor":
            return redirect("doctor_dashboard")
        return redirect("pharmacy_dashboard")


class PlatformLogoutView(View):
    def post(self, request):
        token = request.COOKIES.get("platform_session")
        if token:
            token_hash = hashlib.sha256(token.encode()).hexdigest()
            request.session.pop(f"platform_user_{token_hash}", None)
        resp = redirect("platform_login")
        resp.delete_cookie("platform_session")
        return resp


# ------------------------------------------------------------------
# Pharmacy dashboard
# ------------------------------------------------------------------

@platform_user_required(role="pharmacy_staff")
def pharmacy_dashboard(request):
    user = request.platform_user
    tenant = user.tenant

    pending_count = MedicationOrder.objects.filter(
        tenant=tenant, status="pending"
    ).count()
    active_orders = MedicationOrder.objects.filter(
        tenant=tenant, status__in=["pending", "confirmed", "preparing", "ready"]
    ).select_related("patient").order_by("-ordered_at")[:20]

    return render(request, "dashboard/pharmacy/home.html", {
        "tenant": tenant,
        "user": user,
        "active_orders": active_orders,
        "pending_count": pending_count,
    })


@platform_user_required(role="pharmacy_staff")
def pharmacy_orders(request):
    user = request.platform_user
    tenant = user.tenant
    status_filter = request.GET.get("status", "")
    orders = MedicationOrder.objects.filter(tenant=tenant)
    if status_filter:
        orders = orders.filter(status=status_filter)
    orders = orders.select_related("patient").order_by("-ordered_at")

    pending_count = MedicationOrder.objects.filter(tenant=tenant, status="pending").count()

    return render(request, "dashboard/pharmacy/orders.html", {
        "user": user,
        "tenant": tenant,
        "orders": orders,
        "status_filter": status_filter,
        "statuses": MedicationOrder.STATUS_CHOICES,
        "pending_count": pending_count,
    })


@require_POST
@platform_user_required(role="pharmacy_staff")
def update_order_status(request, order_id):
    """
    Pharmacy updates an order status.
    Triggers an async WhatsApp notification to the patient.
    """
    user = request.platform_user
    order = get_object_or_404(MedicationOrder, id=order_id, tenant=user.tenant)

    new_status = request.POST.get("status")
    note = request.POST.get("note", "")

    valid_transitions = {
        "pending":    ["confirmed", "cancelled"],
        "confirmed":  ["preparing", "cancelled"],
        "preparing":  ["ready", "cancelled"],
        "ready":      ["dispatched", "delivered"],
        "dispatched": ["delivered"],
    }

    if new_status not in valid_transitions.get(order.status, []):
        messages.error(request, f"Cannot move from {order.status} to {new_status}.")
        return redirect("pharmacy_orders")

    old_status = order.status
    order.status = new_status
    if new_status == "confirmed":
        order.confirmed_at = timezone.now()
    if new_status in ("delivered", "cancelled"):
        order.completed_at = timezone.now()
    order.save()

    OrderStatusUpdate.objects.create(
        order=order,
        from_status=old_status,
        to_status=new_status,
        updated_by=user,
        note=note,
    )

    from django_q.tasks import async_task
    async_task("whatsapp_bot.tasks.notify_order_status", str(order.id))

    messages.success(request, f"Order updated to: {new_status}")
    return redirect("pharmacy_orders")


# ------------------------------------------------------------------
# Doctor dashboard
# ------------------------------------------------------------------

@platform_user_required(role="doctor")
def doctor_dashboard(request):
    user = request.platform_user

    if request.method == "POST":
        if "toggle_availability" in request.POST:
            user.is_available = not user.is_available
            user.last_active = timezone.now()
            user.save(update_fields=["is_available", "last_active"])

        elif "accept_session" in request.POST:
            session_id = request.POST.get("accept_session")
            already_active = ConsultSession.objects.filter(
                doctor=user, status="active"
            ).exists()
            if already_active:
                messages.error(request, "Close your current consultation before accepting a new one.")
            else:
                session = ConsultSession.objects.filter(
                    id=session_id, status="queued"
                ).select_related("patient").first()
                if session:
                    session.doctor = user
                    session.status = "active"
                    session.assigned_at = timezone.now()
                    session.started_at = timezone.now()
                    session.save(update_fields=["doctor", "status", "assigned_at", "started_at"])
                    session.conversation.transition("consulting")

                    patient_number = session.patient.get_wa_number()
                    if patient_number:
                        from whatsapp_bot.client import wa_client as _wa
                        _wa.send_text(
                            patient_number,
                            f"🩺 *Dr. {user.full_name}* has accepted your consultation.\n\n"
                            f"Please describe your symptoms or ask your question."
                        )
                    messages.success(request, f"You are now consulting {session.patient.alias}.")
                    remaining = ConsultSession.objects.filter(status="queued").count()
                    _broadcast_queue_update(remaining, active_session_id=session.id)
                else:
                    messages.error(request, "That session is no longer available.")

    queued = ConsultSession.objects.filter(
        status="queued"
    ).select_related("patient").order_by("queued_at")

    my_active = ConsultSession.objects.filter(
        doctor=user, status="active"
    ).select_related("patient").first()

    return render(request, "dashboard/doctor/home.html", {
        "user": user,
        "queued_patients": queued,
        "active_session": my_active,
    })


@platform_user_required(role="doctor")
def doctor_queue_status(request):
    user = request.platform_user
    queued = ConsultSession.objects.filter(status="queued").order_by("queued_at")
    active = ConsultSession.objects.filter(doctor=user, status="active").first()
    return JsonResponse({
        "queue_count": queued.count(),
        "queue": [
            {
                "id": str(s.id),
                "alias": s.patient.alias,
                "symptoms": s.symptoms[:100] if s.symptoms else "",
                "waiting": s.queued_at.isoformat(),
            }
            for s in queued
        ],
        "active_session_id": str(active.id) if active else None,
    })


@platform_user_required(role="doctor")
def consult_detail(request, session_id):
    user = request.platform_user
    session = get_object_or_404(ConsultSession, id=session_id, doctor=user)

    if request.method == "POST":
        clinical_notes = request.POST.get("clinical_notes", "").strip()
        prescription   = request.POST.get("prescription", "").strip()
        session.clinical_notes = clinical_notes
        session.prescription   = prescription
        session.save(update_fields=["clinical_notes", "prescription", "updated_at"])

        if request.POST.get("close_session"):
            session.status   = "closed"
            session.ended_at = timezone.now()
            session.save(update_fields=["status", "ended_at", "updated_at"])
            session.conversation.transition("consult_closed")

            # Make doctor available again
            user.is_available = True
            user.save(update_fields=["is_available", "last_active"])

            # Notify patient
            patient_number = session.patient.get_wa_number()
            if patient_number:
                from whatsapp_bot.client import wa_client as _wa
                rx = f"\n\n📋 *Prescription:* {prescription}" if prescription else ""
                _wa.send_text(
                    patient_number,
                    f"✅ Your consultation with *Dr. {user.full_name}* has ended.\n\n"
                    f"*Notes:* {clinical_notes or 'No notes recorded.'}{rx}\n\n"
                    "Thank you for using OyaTalk. Type *hi* to start a new request."
                )
            messages.success(request, "Consultation closed and patient notified.")
            return redirect("doctor_dashboard")

        messages.success(request, "Notes saved.")

    msgs = session.conversation.messages.order_by("sent_at")
    return render(request, "dashboard/doctor/consult.html", {
        "user": user,
        "session": session,
        "messages": msgs,
        "patient_alias": session.patient.alias,
        "patient_name": session.patient.display_name,
    })


@require_POST
@platform_user_required(role="doctor")
def doctor_reply(request):
    """
    Doctor sends a message to the patient via WhatsApp.
    The patient receives it from the platform number — their number stays hidden.
    """
    user = request.platform_user
    session_id = request.POST.get("session_id")
    body = request.POST.get("message", "").strip()

    if not body:
        return JsonResponse({"error": "Message cannot be empty"}, status=400)

    session = get_object_or_404(ConsultSession, id=session_id, doctor=user)
    patient_number = session.patient.get_wa_number()

    if not patient_number:
        return JsonResponse({"error": "Patient has no WhatsApp number"}, status=400)

    # Send via platform — patient sees it from platform number
    wa_client.send_text(patient_number, f"👨‍⚕️ *Dr. {user.full_name}:*\n\n{body}")

    # Log the outbound message
    from whatsapp_bot.models import Message as WaMessage
    WaMessage.objects.create(
        conversation=session.conversation,
        direction="outbound",
        msg_type="text",
        content=body,
    )

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"status": "sent"})
    return redirect("consult_detail", session_id=session_id)


# ------------------------------------------------------------------
# Prescription PDF download
# ------------------------------------------------------------------

@platform_user_required(role="doctor")
def download_prescription(request, session_id):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.lib import colors
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, HRFlowable, Table, TableStyle,
    )

    user = request.platform_user
    session = get_object_or_404(ConsultSession, id=session_id, doctor=user)

    filename = f"prescription_{session.patient.alias}_{session.queued_at.strftime('%Y%m%d')}.pdf"
    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'

    doc = SimpleDocTemplate(
        response, pagesize=A4,
        topMargin=2 * cm, bottomMargin=2 * cm,
        leftMargin=2.5 * cm, rightMargin=2.5 * cm,
    )
    styles = getSampleStyleSheet()
    green = colors.HexColor("#1a7f4b")
    muted = colors.HexColor("#6b7280")
    light = colors.HexColor("#e5e7eb")
    footer_style = ParagraphStyle(
        "footer", parent=styles["Normal"],
        fontSize=8, textColor=colors.HexColor("#9ca3af"),
    )

    story = []

    # Header
    story.append(Paragraph("<b>OyaTalk Healthcare Platform</b>", styles["Title"]))
    story.append(Paragraph("Medical Consultation Record", styles["Heading2"]))
    story.append(HRFlowable(width="100%", thickness=1.5, color=green))
    story.append(Spacer(1, 0.5 * cm))

    # Session metadata table
    duration = f"{session.duration_minutes} min" if session.duration_minutes else "—"
    info_data = [
        ["Patient alias", session.patient.alias, "Date", session.queued_at.strftime("%d %b %Y")],
        ["Doctor", f"Dr. {user.full_name}", "Session", str(session.id)[:8].upper()],
        ["Status", session.get_status_display(), "Duration", duration],
    ]
    tbl = Table(info_data, colWidths=[3.5 * cm, 6 * cm, 3 * cm, 4.5 * cm])
    tbl.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
        ("TEXTCOLOR", (0, 0), (0, -1), muted),
        ("TEXTCOLOR", (2, 0), (2, -1), muted),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 0.5 * cm))
    story.append(HRFlowable(width="100%", thickness=0.5, color=light))
    story.append(Spacer(1, 0.5 * cm))

    if session.symptoms:
        story.append(Paragraph("<b>Reported Symptoms</b>", styles["Heading3"]))
        story.append(Paragraph(session.symptoms.replace("\n", "<br/>"), styles["Normal"]))
        story.append(Spacer(1, 0.5 * cm))

    if session.clinical_notes:
        story.append(Paragraph("<b>Clinical Notes</b>", styles["Heading3"]))
        story.append(Paragraph(session.clinical_notes.replace("\n", "<br/>"), styles["Normal"]))
        story.append(Spacer(1, 0.5 * cm))

    if session.prescription:
        story.append(Paragraph("<b>Prescription</b>", styles["Heading3"]))
        story.append(Paragraph(session.prescription.replace("\n", "<br/>"), styles["Normal"]))
        story.append(Spacer(1, 1 * cm))

    if not (session.symptoms or session.clinical_notes or session.prescription):
        story.append(Paragraph(
            "<i>No clinical notes or prescription recorded for this session.</i>",
            styles["Normal"],
        ))
        story.append(Spacer(1, 1 * cm))

    # Footer
    story.append(HRFlowable(width="100%", thickness=0.5, color=light))
    story.append(Spacer(1, 0.3 * cm))
    story.append(Paragraph(
        f"<i>Generated by OyaTalk · {timezone.now().strftime('%d %b %Y, %H:%M')} WAT · "
        "Patient phone number not stored in this document (alias only). "
        "This document is for informational purposes.</i>",
        footer_style,
    ))

    doc.build(story)
    return response
