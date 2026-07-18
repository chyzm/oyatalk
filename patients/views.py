"""
Patient web authentication views.
Handles: register, login (email/password + OTP), logout,
account linking (WA ↔ web), and dashboard.
"""
import hashlib
import secrets
import string
from datetime import timedelta

from django.shortcuts import render, redirect
from django.http import JsonResponse
from django.views import View
from django.utils import timezone
from django.contrib import messages
from django.conf import settings
from django_ratelimit.decorators import ratelimit
from django.utils.decorators import method_decorator

from patients.models import (
    Patient, PatientAuth, OTPToken,
    AccountLinkRequest, PatientSession, hash_number,
)


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _generate_otp(length: int = 6) -> str:
    return "".join(secrets.choice(string.digits) for _ in range(length))


def _generate_session_token() -> str:
    return secrets.token_urlsafe(48)


def _create_session(patient: Patient, request) -> str:
    token = _generate_session_token()
    PatientSession.objects.create(
        patient=patient,
        session_token_hash=hashlib.sha256(token.encode()).hexdigest(),
        device_info=request.META.get("HTTP_USER_AGENT", "")[:255],
        ip_address=request.META.get("REMOTE_ADDR"),
        expires_at=timezone.now() + timedelta(days=settings.PATIENT_SESSION_EXPIRY_DAYS),
    )
    return token


def _get_current_patient(request) -> Patient | None:
    token = request.COOKIES.get("patient_session")
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    session = PatientSession.objects.filter(
        session_token_hash=token_hash,
        is_active=True,
        expires_at__gt=timezone.now(),
    ).select_related("patient").first()
    return session.patient if session else None


def patient_required(view_func):
    """Decorator — redirects to login if patient not authenticated."""
    def wrapper(request, *args, **kwargs):
        patient = _get_current_patient(request)
        if not patient:
            return redirect("patient_login")
        request.patient = patient
        return view_func(request, *args, **kwargs)
    return wrapper


# ------------------------------------------------------------------
# Register
# ------------------------------------------------------------------

class PatientRegisterView(View):
    template = "patients/register.html"

    def get(self, request):
        if _get_current_patient(request):
            return redirect("patient_dashboard")
        return render(request, self.template)

    def post(self, request):
        email = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")
        name = request.POST.get("name", "").strip()

        if not all([email, password, name]):
            messages.error(request, "All fields are required.")
            return render(request, self.template)

        if len(password) < 8:
            messages.error(request, "Password must be at least 8 characters.")
            return render(request, self.template)

        # Check email not already registered
        if PatientAuth.objects.filter(email=email).exists():
            messages.error(request, "An account with this email already exists. Please log in.")
            return render(request, self.template)

        # Create patient (State B — web only)
        patient = Patient.objects.create(
            alias=Patient.generate_alias(),
            display_name=name,
            email=email,
            registration_source="web",
        )
        auth = PatientAuth(patient=patient, email=email, method="email_password")
        auth.set_password(password)
        auth.save()

        # Send email verification OTP
        self._send_email_verification(patient, email)

        messages.success(
            request,
            "Account created! Check your email for a verification code."
        )
        return redirect("patient_verify_email")

    def _send_email_verification(self, patient: Patient, email: str):
        from django.core.mail import send_mail
        from django.template.loader import render_to_string
        otp = _generate_otp()
        OTPToken.objects.create(
            patient=patient,
            token_hash=OTPToken.hash_token(otp),
            purpose="email_verify",
            channel="email",
            expires_at=timezone.now() + timedelta(minutes=settings.OTP_EXPIRY_MINUTES),
        )
        ctx = {"otp": otp, "name": patient.display_name or "there",
               "expiry_minutes": settings.OTP_EXPIRY_MINUTES}
        send_mail(
            subject="Verify your OyaTalk email",
            message=f"Your verification code is: {otp}\n\nExpires in {settings.OTP_EXPIRY_MINUTES} minutes.",
            html_message=render_to_string("email/verify_email.html", ctx),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=True,
        )


# ------------------------------------------------------------------
# Login — email/password
# ------------------------------------------------------------------

class PatientLoginView(View):
    template = "patients/login.html"
    @method_decorator(ratelimit(key="ip", rate="10/m", block=True))
    def dispatch(self, *args, **kwargs):
        return super().dispatch(*args, **kwargs)

    def get(self, request):
        if _get_current_patient(request):
            return redirect("patient_dashboard")
        return render(request, self.template)

    def post(self, request):
        method = request.POST.get("method", "email")

        if method == "email":
            return self._login_email(request)
        elif method == "otp_request":
            return self._request_otp(request)
        elif method == "otp_verify":
            return self._verify_otp(request)

        messages.error(request, "Invalid login method.")
        return render(request, self.template)

    def _login_email(self, request):
        email = request.POST.get("email", "").strip().lower()
        password = request.POST.get("password", "")

        try:
            auth = PatientAuth.objects.select_related("patient").get(email=email)
        except PatientAuth.DoesNotExist:
            messages.error(request, "Invalid email or password.")
            return render(request, self.template)

        if not auth.check_password(password):
            messages.error(request, "Invalid email or password.")
            return render(request, self.template)

        return self._complete_login(request, auth.patient)

    def _request_otp(self, request):
        """Send OTP to patient's WhatsApp or email for phone-OTP login."""
        phone = request.POST.get("phone", "").strip()
        if not phone:
            messages.error(request, "Please enter your phone number.")
            return render(request, self.template)

        number_hash = hash_number(phone)
        patient = Patient.objects.filter(wa_number_hash=number_hash).first()

        if not patient:
            messages.error(request, "No account found with this WhatsApp number.")
            return render(request, self.template)

        otp = _generate_otp()
        OTPToken.objects.filter(
            patient=patient, purpose="login", used=False
        ).update(used=True)  # invalidate old tokens

        OTPToken.objects.create(
            patient=patient,
            token_hash=OTPToken.hash_token(otp),
            purpose="login",
            channel="whatsapp",
            expires_at=timezone.now() + timedelta(minutes=settings.OTP_EXPIRY_MINUTES),
        )

        from django_q.tasks import async_task
        async_task("whatsapp_bot.tasks.send_otp_whatsapp", str(patient.id), otp, "login")

        request.session["otp_patient_id"] = str(patient.id)
        messages.success(request, "OTP sent to your WhatsApp. Enter it below.")
        return render(request, self.template, {"show_otp_field": True})

    def _verify_otp(self, request):
        otp = request.POST.get("otp", "").strip()
        patient_id = request.session.get("otp_patient_id")

        if not patient_id:
            messages.error(request, "Session expired. Please try again.")
            return render(request, self.template)

        token = OTPToken.objects.filter(
            patient_id=patient_id,
            token_hash=OTPToken.hash_token(otp),
            purpose="login",
            used=False,
            expires_at__gt=timezone.now(),
        ).first()

        if not token:
            messages.error(request, "Invalid or expired OTP.")
            return render(request, self.template, {"show_otp_field": True})

        token.used = True
        token.save(update_fields=["used"])

        patient = Patient.objects.get(id=patient_id)
        return self._complete_login(request, patient)

    def _complete_login(self, request, patient: Patient):
        session_token = _create_session(patient, request)
        response = redirect("patient_dashboard")
        response.set_cookie(
            "patient_session",
            session_token,
            max_age=settings.PATIENT_SESSION_EXPIRY_DAYS * 86400,
            httponly=True,
            samesite="Lax",
            secure=not settings.DEBUG,
        )
        return response


# ------------------------------------------------------------------
# Logout
# ------------------------------------------------------------------

class PatientLogoutView(View):
    def post(self, request):
        token = request.COOKIES.get("patient_session")
        if token:
            token_hash = hashlib.sha256(token.encode()).hexdigest()
            PatientSession.objects.filter(session_token_hash=token_hash).update(is_active=False)
        response = redirect("patient_login")
        response.delete_cookie("patient_session")
        return response


# ------------------------------------------------------------------
# Dashboard
# ------------------------------------------------------------------

@patient_required
def patient_dashboard(request):
    patient = request.patient
    context = {
        "patient": patient,
        "recent_orders": patient.orders.order_by("-ordered_at")[:5],
        "recent_consults": patient.consult_sessions.select_related("doctor").order_by("-queued_at")[:5],
        "is_fully_linked": patient.is_fully_linked,
    }
    return render(request, "patients/dashboard.html", context)


# ------------------------------------------------------------------
# Account linking — web-initiated
# ------------------------------------------------------------------

class LinkWhatsAppView(View):
    template = "patients/link_whatsapp.html"

    @patient_required
    def get(self, request):
        return render(request, self.template)

    @patient_required
    def post(self, request):
        phone = request.POST.get("phone", "").strip()
        if not phone:
            messages.error(request, "Please enter a WhatsApp number.")
            return render(request, self.template)

        patient = request.patient
        number_hash = hash_number(phone)

        # Check if number already belongs to another patient
        existing = Patient.objects.filter(wa_number_hash=number_hash).exclude(id=patient.id).first()
        if existing:
            messages.error(request, "This WhatsApp number is already registered to another account.")
            return render(request, self.template)

        # Create link request
        from django.conf import settings
        link_request = AccountLinkRequest.objects.create(
            patient=patient,
            wa_number_hash=number_hash,
            status="pending",
            initiated_from="web",
            expires_at=timezone.now() + timedelta(hours=settings.ACCOUNT_LINK_EXPIRY_HOURS),
        )
        link_request.web_confirmed = True
        link_request.save(update_fields=["web_confirmed"])

        # Send OTP to the WhatsApp number for confirmation
        otp = _generate_otp()
        OTPToken.objects.create(
            patient=patient,
            token_hash=OTPToken.hash_token(otp),
            purpose="account_link",
            channel="whatsapp",
            expires_at=timezone.now() + timedelta(minutes=settings.OTP_EXPIRY_MINUTES),
        )
        from django_q.tasks import async_task
        async_task("whatsapp_bot.tasks.send_otp_whatsapp", str(patient.id), otp, "account_link")

        messages.success(
            request,
            "A confirmation code has been sent to that WhatsApp number. "
            "Reply with the code in WhatsApp to complete the link."
        )
        return redirect("patient_dashboard")


# ------------------------------------------------------------------
# Email verification
# ------------------------------------------------------------------

class VerifyEmailView(View):
    template = "patients/verify_email.html"

    def get(self, request):
        return render(request, self.template)

    def post(self, request):
        otp = request.POST.get("otp", "").strip()
        patient = _get_current_patient(request)

        if not patient:
            # Not logged in yet — find by recent unverified auth
            messages.error(request, "Please log in first.")
            return redirect("patient_login")

        token = OTPToken.objects.filter(
            patient=patient,
            token_hash=OTPToken.hash_token(otp),
            purpose="email_verify",
            used=False,
            expires_at__gt=timezone.now(),
        ).first()

        if not token:
            messages.error(request, "Invalid or expired code.")
            return render(request, self.template)

        token.used = True
        token.save(update_fields=["used"])

        PatientAuth.objects.filter(patient=patient).update(email_verified=True)
        messages.success(request, "Email verified! Welcome to OyaTalk.")
        return redirect("patient_dashboard")
