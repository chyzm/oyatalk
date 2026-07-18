import uuid
import hashlib
from django.db import models
from django.contrib.auth.hashers import make_password, check_password
from cryptography.fernet import Fernet
from django.conf import settings


def encrypt_number(phone: str) -> str:
    f = Fernet(settings.FIELD_ENCRYPTION_KEY.encode())
    return f.encrypt(phone.encode()).decode()


def decrypt_number(token: str) -> str:
    f = Fernet(settings.FIELD_ENCRYPTION_KEY.encode())
    return f.decrypt(token.encode()).decode()


def hash_number(phone: str) -> str:
    normalised = phone.strip().replace(" ", "").replace("-", "")
    if not normalised.startswith("+"):
        normalised = "+" + normalised
    return hashlib.sha256(normalised.encode()).hexdigest()


class Patient(models.Model):
    REGISTRATION_SOURCE = [
        ("whatsapp", "WhatsApp"),
        ("web", "Web"),
        ("linked", "Linked"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    alias = models.CharField(max_length=16, unique=True, db_index=True)
    display_name = models.CharField(max_length=120)
    email = models.EmailField(blank=True, null=True)
    wa_number_encrypted = models.TextField(blank=True, null=True)
    wa_number_hash = models.CharField(max_length=64, blank=True, null=True, db_index=True)
    registration_source = models.CharField(max_length=16, choices=REGISTRATION_SOURCE, default="whatsapp")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    location_text = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    first_seen = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "patient"
        ordering = ["-first_seen"]

    def __str__(self):
        return f"{self.alias} — {self.display_name}"

    def set_wa_number(self, phone: str):
        self.wa_number_encrypted = encrypt_number(phone)
        self.wa_number_hash = hash_number(phone)

    def get_wa_number(self) -> str:
        if not self.wa_number_encrypted:
            return None
        return decrypt_number(self.wa_number_encrypted)

    @property
    def has_whatsapp(self):
        return bool(self.wa_number_encrypted)

    @property
    def has_web_auth(self):
        return hasattr(self, "auth") and self.auth is not None

    @property
    def is_fully_linked(self):
        return self.has_whatsapp and self.has_web_auth

    @classmethod
    def generate_alias(cls):
        import random
        while True:
            alias = f"P-{random.randint(1000, 9999)}"
            if not cls.objects.filter(alias=alias).exists():
                return alias


class PatientAuth(models.Model):
    METHOD_CHOICES = [
        ("email_password", "Email & Password"),
        ("phone_otp", "Phone OTP"),
        ("both", "Both"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.OneToOneField(Patient, on_delete=models.CASCADE, related_name="auth")
    email = models.EmailField(unique=True)
    password_hash = models.CharField(max_length=256, blank=True, null=True)
    method = models.CharField(max_length=20, choices=METHOD_CHOICES, default="email_password")
    email_verified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "patient_auth"

    def set_password(self, raw_password: str):
        self.password_hash = make_password(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password(raw_password, self.password_hash)

    def __str__(self):
        return f"Auth({self.patient.alias}, {self.method})"


class OTPToken(models.Model):
    PURPOSE_CHOICES = [
        ("login", "Login"),
        ("account_link", "Account Link"),
        ("email_verify", "Email Verification"),
        ("password_reset", "Password Reset"),
    ]
    CHANNEL_CHOICES = [
        ("whatsapp", "WhatsApp"),
        ("email", "Email"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="otp_tokens")
    token_hash = models.CharField(max_length=64)
    purpose = models.CharField(max_length=20, choices=PURPOSE_CHOICES)
    channel = models.CharField(max_length=16, choices=CHANNEL_CHOICES, default="whatsapp")
    used = models.BooleanField(default=False)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "otp_token"
        indexes = [models.Index(fields=["token_hash", "purpose", "used"])]

    @classmethod
    def hash_token(cls, raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode()).hexdigest()

    def __str__(self):
        return f"OTP({self.patient.alias}, {self.purpose}, used={self.used})"


class AccountLinkRequest(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("confirmed", "Confirmed"),
        ("declined", "Declined"),
        ("expired", "Expired"),
    ]
    INITIATED_FROM = [
        ("web", "Web"),
        ("whatsapp", "WhatsApp"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="link_requests")
    wa_number_hash = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="pending")
    initiated_from = models.CharField(max_length=16, choices=INITIATED_FROM)
    web_confirmed = models.BooleanField(default=False)
    wa_confirmed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "account_link_request"

    @property
    def fully_confirmed(self):
        return self.web_confirmed and self.wa_confirmed

    def __str__(self):
        return f"LinkRequest({self.patient.alias}, {self.status})"


class PatientSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="sessions")
    session_token_hash = models.CharField(max_length=64, db_index=True)
    device_info = models.CharField(max_length=255, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    last_used = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "patient_session"

    def __str__(self):
        return f"Session({self.patient.alias}, active={self.is_active})"
