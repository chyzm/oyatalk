import uuid
from django.db import models
from consults.models import ConsultSession


class CallLog(models.Model):
    """
    Every voice/video call brokered through the platform.
    Real numbers are stored encrypted — visible only to super admin.
    """
    CALL_TYPE = [
        ("voice", "Voice Call"),
        ("video", "Video Call"),
    ]
    STATUS = [
        ("initiated", "Initiated"),
        ("ringing", "Ringing"),
        ("connected", "Connected"),
        ("ended", "Ended"),
        ("missed", "Missed"),
        ("failed", "Failed"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    consult_session = models.ForeignKey(
        ConsultSession, on_delete=models.CASCADE, related_name="call_logs"
    )

    call_type = models.CharField(max_length=8, choices=CALL_TYPE)
    wa_call_id = models.CharField(max_length=128, blank=True, db_index=True)
    status = models.CharField(max_length=16, choices=STATUS, default="initiated")

    # Both numbers encrypted — decrypted only in admin dashboard
    patient_wa_number_encrypted = models.TextField(blank=True)
    doctor_wa_number_encrypted = models.TextField(blank=True)

    duration_seconds = models.PositiveIntegerField(default=0)
    recording_url = models.URLField(max_length=512, blank=True)  # admin-only access
    recording_expires_at = models.DateTimeField(null=True, blank=True)

    initiated_at = models.DateTimeField(auto_now_add=True)
    connected_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "call_log"
        ordering = ["-initiated_at"]

    def __str__(self):
        return f"Call({self.call_type}, {self.status}, {self.duration_seconds}s)"
