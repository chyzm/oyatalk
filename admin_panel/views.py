"""
Super admin views. Only PlatformUsers with role='superadmin' can access.
Real WA numbers are decrypted here and here only — every access is logged.
"""
import hashlib
import secrets
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.http import require_POST
from django.utils import timezone
from django.contrib import messages
from django.db.models import Count, Q
from django.core.paginator import Paginator
from django.conf import settings

from tenants.models import Tenant, KYCDocument, PlatformUser
from patients.models import Patient, decrypt_number
from orders.models import MedicationOrder
from consults.models import ConsultSession
from calls.models import CallLog
from admin_panel.models import AdminAuditLog


# ------------------------------------------------------------------
# Auth
# ------------------------------------------------------------------

def _get_admin(request):
    token = request.COOKIES.get("admin_session")
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    user_id = request.session.get(f"admin_{token_hash}")
    if not user_id:
        return None
    return PlatformUser.objects.filter(id=user_id, role="superadmin", is_active=True).first()


def admin_required(view_func):
    def wrapper(request, *args, **kwargs):
        admin = _get_admin(request)
        if not admin:
            return redirect("admin_login")
        request.admin_user = admin
        return view_func(request, *args, **kwargs)
    wrapper.__name__ = view_func.__name__
    return wrapper


def _log(admin, action, detail="", obj_type="", obj_id="", request=None):
    AdminAuditLog.objects.create(
        admin=admin, action=action, detail=detail,
        obj_type=obj_type, obj_id=str(obj_id),
        ip_address=request.META.get("REMOTE_ADDR") if request else None,
    )


# ------------------------------------------------------------------
# Login / Logout
# ------------------------------------------------------------------

from django.views import View
from django_ratelimit.decorators import ratelimit
from django.utils.decorators import method_decorator

class AdminLoginView(View):
    template = "admin_panel/login.html"

    def get(self, request):
        if _get_admin(request):
            return redirect("admin_dashboard")
        return render(request, self.template)

    @method_decorator(ratelimit(key="ip", rate="10/m", block=True))
    def post(self, request):
        email    = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")
        user = PlatformUser.objects.filter(email=email, role="superadmin", is_active=True).first()
        if not user or not user.check_password(password):
            messages.error(request, "Invalid credentials.")
            return render(request, self.template)

        token = secrets.token_urlsafe(48)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        request.session[f"admin_{token_hash}"] = str(user.id)
        _log(user, "admin_login", f"IP: {request.META.get('REMOTE_ADDR')}", request=request)

        resp = redirect("admin_dashboard")
        resp.set_cookie("admin_session", token, max_age=8*3600,
                        httponly=True, samesite="Strict", secure=not settings.DEBUG)
        return resp


class AdminLogoutView(View):
    def post(self, request):
        admin = _get_admin(request)
        if admin:
            _log(admin, "admin_logout", request=request)
        token = request.COOKIES.get("admin_session")
        if token:
            request.session.pop(f"admin_{hashlib.sha256(token.encode()).hexdigest()}", None)
        resp = redirect("admin_login")
        resp.delete_cookie("admin_session")
        return resp


# ------------------------------------------------------------------
# Dashboard
# ------------------------------------------------------------------

@admin_required
def admin_dashboard(request):
    today = timezone.now().date()
    stats = {
        "tenants_total":   Tenant.objects.count(),
        "tenants_pending": Tenant.objects.filter(kyc_status="pending").count(),
        "tenants_active":  Tenant.objects.filter(kyc_status="approved", is_active=True).count(),
        "patients_total":  Patient.objects.count(),
        "patients_linked": Patient.objects.filter(registration_source="linked").count(),
        "orders_today":    MedicationOrder.objects.filter(ordered_at__date=today).count(),
        "consults_today":  ConsultSession.objects.filter(queued_at__date=today).count(),
        "calls_today":     CallLog.objects.filter(initiated_at__date=today).count(),
        "pending_kyc":     KYCDocument.objects.filter(status="pending").count(),
    }
    recent_tenants = Tenant.objects.order_by("-created_at")[:5]
    recent_orders  = MedicationOrder.objects.select_related("patient","tenant").order_by("-ordered_at")[:8]
    audit_log      = AdminAuditLog.objects.select_related("admin").order_by("-created_at")[:10]
    return render(request, "admin_panel/dashboard.html", {
        "admin": request.admin_user, "stats": stats,
        "recent_tenants": recent_tenants, "recent_orders": recent_orders,
        "audit_log": audit_log,
    })


# ------------------------------------------------------------------
# Tenants
# ------------------------------------------------------------------

@admin_required
def tenant_list(request):
    qs = Tenant.objects.annotate(
        order_count=Count("orders", distinct=True),
        user_count=Count("users", distinct=True),
    ).order_by("-created_at")

    if request.GET.get("status"): qs = qs.filter(kyc_status=request.GET["status"])
    if request.GET.get("type"):   qs = qs.filter(type=request.GET["type"])
    if request.GET.get("q"):
        q = request.GET["q"]
        qs = qs.filter(Q(name__icontains=q)|Q(email__icontains=q)|Q(city__icontains=q))

    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "admin_panel/tenants/list.html", {
        "admin": request.admin_user, "tenants": page,
        "status_filter": request.GET.get("status",""),
        "type_filter": request.GET.get("type",""),
        "search": request.GET.get("q",""),
    })


@admin_required
def tenant_detail(request, tenant_id):
    tenant = get_object_or_404(Tenant, id=tenant_id)
    return render(request, "admin_panel/tenants/detail.html", {
        "admin": request.admin_user, "tenant": tenant,
        "kyc_docs": tenant.kyc_documents.all(),
        "users": tenant.users.all(),
        "orders": tenant.orders.select_related("patient").order_by("-ordered_at")[:20],
    })


@require_POST
@admin_required
def tenant_kyc_action(request, tenant_id):
    admin  = request.admin_user
    tenant = get_object_or_404(Tenant, id=tenant_id)
    action = request.POST.get("action")
    reason = request.POST.get("reason", "")

    if action == "approve":
        tenant.kyc_status = "approved"
        tenant.is_active  = True
        tenant.approved_at = timezone.now()
        tenant.approved_by = admin
        tenant.save()
        _log(admin, "kyc_approved", f"Approved: {tenant.name}", "Tenant", tenant.id, request)
        messages.success(request, f"{tenant.name} approved and activated.")

    elif action == "reject":
        tenant.kyc_status = "rejected"
        tenant.is_active  = False
        tenant.save()
        tenant.kyc_documents.filter(status="pending").update(
            status="rejected", rejection_reason=reason,
            reviewed_by=admin, reviewed_at=timezone.now()
        )
        _log(admin, "kyc_rejected", f"Rejected: {tenant.name} — {reason}", "Tenant", tenant.id, request)
        messages.warning(request, f"{tenant.name} rejected.")

    elif action == "suspend":
        tenant.kyc_status = "suspended"
        tenant.is_active  = False
        tenant.save()
        _log(admin, "tenant_suspended", tenant.name, "Tenant", tenant.id, request)
        messages.warning(request, f"{tenant.name} suspended.")

    elif action == "reactivate":
        tenant.kyc_status = "approved"
        tenant.is_active  = True
        tenant.save()
        _log(admin, "tenant_reactivated", tenant.name, "Tenant", tenant.id, request)
        messages.success(request, f"{tenant.name} reactivated.")

    return redirect("admin_tenant_detail", tenant_id=tenant_id)


# ------------------------------------------------------------------
# KYC queue
# ------------------------------------------------------------------

@admin_required
def kyc_queue(request):
    pending = KYCDocument.objects.filter(
        status="pending"
    ).select_related("tenant").order_by("submitted_at")
    return render(request, "admin_panel/kyc/queue.html", {
        "admin": request.admin_user,
        "pending_docs": pending,
        "pending_count": pending.count(),
    })


@require_POST
@admin_required
def kyc_doc_action(request, doc_id):
    admin  = request.admin_user
    doc    = get_object_or_404(KYCDocument, id=doc_id)
    action = request.POST.get("action")
    reason = request.POST.get("reason", "")

    doc.reviewed_by = admin
    doc.reviewed_at = timezone.now()
    if action == "verify":
        doc.status = "verified"
        _log(admin, "kyc_doc_verified", f"{doc.doc_type} for {doc.tenant.name}", "KYCDocument", doc.id, request)
        messages.success(request, "Document verified.")
    elif action == "reject":
        doc.status = "rejected"
        doc.rejection_reason = reason
        _log(admin, "kyc_doc_rejected", f"{doc.doc_type} for {doc.tenant.name}: {reason}", "KYCDocument", doc.id, request)
        messages.warning(request, "Document rejected.")
    doc.save()
    return redirect("admin_kyc_queue")


# ------------------------------------------------------------------
# Patients — real number shown here only
# ------------------------------------------------------------------

@admin_required
def patient_list(request):
    admin = request.admin_user
    _log(admin, "viewed_patient_list", request=request)
    qs = Patient.objects.annotate(
        order_count=Count("orders", distinct=True),
        consult_count=Count("consult_sessions", distinct=True),
    ).order_by("-first_seen")

    if request.GET.get("q"):
        q = request.GET["q"]
        qs = qs.filter(Q(alias__icontains=q)|Q(display_name__icontains=q)|Q(email__icontains=q))
    if request.GET.get("source"):
        qs = qs.filter(registration_source=request.GET["source"])

    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "admin_panel/patients/list.html", {
        "admin": admin, "patients": page,
        "search": request.GET.get("q",""),
        "source": request.GET.get("source",""),
    })


@admin_required
def patient_detail(request, patient_id):
    admin   = request.admin_user
    patient = get_object_or_404(Patient, id=patient_id)

    real_number = None
    if patient.wa_number_encrypted:
        real_number = decrypt_number(patient.wa_number_encrypted)
        _log(admin, "decrypted_patient_number",
             f"Accessed WA number for {patient.alias}", "Patient", patient.id, request)

    return render(request, "admin_panel/patients/detail.html", {
        "admin": admin, "patient": patient,
        "real_number": real_number,
        "orders": patient.orders.select_related("tenant").order_by("-ordered_at"),
        "consults": patient.consult_sessions.select_related("doctor").order_by("-queued_at"),
        "calls": CallLog.objects.filter(consult_session__patient=patient).order_by("-initiated_at"),
    })


# ------------------------------------------------------------------
# Call logs
# ------------------------------------------------------------------

@admin_required
def call_logs(request):
    admin = request.admin_user
    qs = CallLog.objects.select_related(
        "consult_session__patient", "consult_session__doctor"
    ).order_by("-initiated_at")

    if request.GET.get("type"):    qs = qs.filter(call_type=request.GET["type"])
    if request.GET.get("status"):  qs = qs.filter(status=request.GET["status"])
    if request.GET.get("from"):    qs = qs.filter(initiated_at__date__gte=request.GET["from"])
    if request.GET.get("to"):      qs = qs.filter(initiated_at__date__lte=request.GET["to"])

    calls_data = []
    for call in qs[:300]:
        try:
            p_num = decrypt_number(call.patient_wa_number_encrypted) if call.patient_wa_number_encrypted else None
            d_num = decrypt_number(call.doctor_wa_number_encrypted)  if call.doctor_wa_number_encrypted  else None
        except Exception:
            p_num = d_num = "[decrypt error]"
        calls_data.append({"call": call, "patient_number": p_num, "doctor_number": d_num})

    _log(admin, "viewed_call_logs", f"Viewed {len(calls_data)} call logs", request=request)

    return render(request, "admin_panel/calls/logs.html", {
        "admin": admin, "calls_data": calls_data,
        "total": qs.count(),
        "call_type": request.GET.get("type",""),
        "status":    request.GET.get("status",""),
        "date_from": request.GET.get("from",""),
        "date_to":   request.GET.get("to",""),
    })


# ------------------------------------------------------------------
# Platform users
# ------------------------------------------------------------------

@admin_required
def platform_users(request):
    qs = PlatformUser.objects.select_related("tenant").order_by("-created_at")
    if request.GET.get("q"):
        q = request.GET["q"]
        qs = qs.filter(Q(full_name__icontains=q) | Q(email__icontains=q))
    if request.GET.get("role"):
        qs = qs.filter(role=request.GET["role"])
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "admin_panel/users/list.html", {
        "admin": request.admin_user, "users": page,
        "search": request.GET.get("q", ""),
        "role_filter": request.GET.get("role", ""),
    })


@require_POST
@admin_required
def toggle_user_active(request, user_id):
    admin = request.admin_user
    user  = get_object_or_404(PlatformUser, id=user_id)
    user.is_active = not user.is_active
    user.save(update_fields=["is_active"])
    action = "activated" if user.is_active else "deactivated"
    _log(admin, f"user_{action}", f"{user.full_name} ({user.role})", "PlatformUser", user.id, request)
    messages.success(request, f"{user.full_name} {action}.")
    return redirect("admin_platform_users")


# ------------------------------------------------------------------
# Audit log
# ------------------------------------------------------------------

@admin_required
def audit_log_view(request):
    logs = AdminAuditLog.objects.select_related("admin").order_by("-created_at")
    if request.GET.get("action"): logs = logs.filter(action__icontains=request.GET["action"])
    if request.GET.get("admin_id"): logs = logs.filter(admin_id=request.GET["admin_id"])
    page = Paginator(logs, 50).get_page(request.GET.get("page"))
    return render(request, "admin_panel/audit_log.html", {
        "admin": request.admin_user,
        "logs": page,
        "action_filter": request.GET.get("action",""),
        "admin_filter": request.GET.get("admin_id",""),
        "admins": PlatformUser.objects.filter(role="superadmin"),
    })
