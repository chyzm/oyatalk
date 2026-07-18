"""
Public tenant self-registration.
Pharmacies and doctor practices register here, upload KYC docs,
and wait for admin review before going live.
"""
import re
from django.shortcuts import render, redirect
from django.views import View
from tenants.models import Tenant, KYCDocument, PlatformUser


class TenantRegisterView(View):
    template = "tenants/register.html"

    def get(self, request):
        return render(request, self.template, {
            "tenant_type": request.GET.get("type", "pharmacy"),
        })

    def post(self, request):
        tenant_type     = request.POST.get("tenant_type", "pharmacy")
        name            = request.POST.get("name", "").strip()
        address         = request.POST.get("address", "").strip()
        city            = request.POST.get("city", "").strip()
        state_field     = request.POST.get("state", "").strip()
        phone           = request.POST.get("phone", "").strip()
        email           = request.POST.get("email", "").strip().lower()
        owner_name      = request.POST.get("owner_name", "").strip()
        owner_email     = request.POST.get("owner_email", "").strip().lower()
        owner_password  = request.POST.get("owner_password", "")
        owner_password2 = request.POST.get("owner_password2", "")
        doc_file        = request.FILES.get("kyc_document")
        doc_type        = request.POST.get("doc_type", "")

        errors = []
        if not name:        errors.append("Business name is required.")
        if not city:        errors.append("City is required.")
        if not owner_name:  errors.append("Owner / contact name is required.")
        if not owner_email or not re.match(r"[^@]+@[^@]+\.[^@]+", owner_email):
            errors.append("A valid owner email is required.")
        if len(owner_password) < 8:
            errors.append("Password must be at least 8 characters.")
        if owner_password != owner_password2:
            errors.append("Passwords do not match.")
        if PlatformUser.objects.filter(email=owner_email).exists():
            errors.append("An account with this email already exists.")
        if not doc_file:    errors.append("At least one KYC document is required.")
        if not doc_type:    errors.append("Document type is required.")

        if errors:
            return render(request, self.template, {
                "tenant_type": tenant_type,
                "errors": errors,
                "post": request.POST,
            })

        tenant = Tenant.objects.create(
            name=name, type=tenant_type,
            address=address, city=city, state=state_field,
            phone=phone, email=email,
            kyc_status="pending", is_active=False,
        )

        kyc = KYCDocument(tenant=tenant, doc_type=doc_type)
        kyc.document_file = doc_file
        kyc.save()

        role = "pharmacy_staff" if tenant_type == "pharmacy" else "doctor"
        owner = PlatformUser(tenant=tenant, role=role,
                             full_name=owner_name, email=owner_email)
        owner.set_password(owner_password)
        owner.save()

        return redirect("tenant_register_success")


def tenant_register_success(request):
    return render(request, "tenants/register_success.html")
