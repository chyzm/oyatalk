import uuid
from django.db import models
from django.contrib.auth.hashers import make_password, check_password


class Tenant(models.Model):
    TYPE_CHOICES = [
        ("pharmacy", "Pharmacy"),
        ("doctor_practice", "Doctor Practice"),
    ]
    KYC_STATUS = [
        ("pending", "Pending Review"),
        ("approved", "Approved"),
        ("rejected", "Rejected"),
        ("suspended", "Suspended"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    kyc_status = models.CharField(max_length=16, choices=KYC_STATUS, default="pending")

    # WhatsApp Business integration
    whatsapp_phone_number_id = models.CharField(max_length=64, blank=True)
    meta_access_token = models.TextField(blank=True)  # encrypted in production via env/vault

    # Location — required for pharmacy geo-routing
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)

    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    website = models.URLField(blank=True)

    is_active = models.BooleanField(default=False)  # only True after KYC approval
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        "PlatformUser",
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="approved_tenants",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "tenant"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.name} ({self.type})"

    @property
    def is_pharmacy(self):
        return self.type == "pharmacy"

    @property
    def is_doctor_practice(self):
        return self.type == "doctor_practice"


class KYCDocument(models.Model):
    DOC_TYPE = [
        ("cac", "CAC Certificate"),
        ("pharmacy_license", "Pharmacy License"),
        ("medical_license", "Medical License / MDCN"),
        ("director_id", "Director ID"),
        ("utility_bill", "Utility Bill"),
    ]
    STATUS = [
        ("pending", "Pending"),
        ("verified", "Verified"),
        ("rejected", "Rejected"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="kyc_documents")
    doc_type = models.CharField(max_length=30, choices=DOC_TYPE)
    document_file = models.FileField(upload_to="kyc/%Y/%m/", blank=True)
    file_url = models.URLField(max_length=512, blank=True)
    status = models.CharField(max_length=16, choices=STATUS, default="pending")
    rejection_reason = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        "PlatformUser", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="reviewed_docs"
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "kyc_document"

    def __str__(self):
        return f"{self.tenant.name} — {self.doc_type} ({self.status})"


class PlatformUser(models.Model):
    """
    Staff accounts for pharmacies, doctors, and super admins.
    Separate from Patient — these are the providers, not the patients.
    """
    ROLE_CHOICES = [
        ("superadmin", "Super Admin"),
        ("pharmacy_staff", "Pharmacy Staff"),
        ("pharmacist", "Pharmacist"),
        ("doctor", "Doctor"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, null=True, blank=True,
        on_delete=models.CASCADE, related_name="users"
    )  # null for superadmin
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    full_name = models.CharField(max_length=150)
    email = models.EmailField(unique=True)
    password_hash = models.CharField(max_length=256)
    phone = models.CharField(max_length=30, blank=True)

    # Doctor-specific
    specialty = models.CharField(max_length=100, blank=True)
    license_number = models.CharField(max_length=100, blank=True)
    is_available = models.BooleanField(default=False)  # toggles availability for consults
    last_active = models.DateTimeField(null=True, blank=True)

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "platform_user"
        ordering = ["-created_at"]

    def set_password(self, raw_password: str):
        self.password_hash = make_password(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password(raw_password, self.password_hash)

    @property
    def is_superadmin(self):
        return self.role == "superadmin"

    @property
    def is_doctor(self):
        return self.role == "doctor"

    def __str__(self):
        return f"{self.full_name} ({self.role})"
