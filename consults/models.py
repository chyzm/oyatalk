import uuid
from django.db import models
from patients.models import Patient
from tenants.models import PlatformUser
from whatsapp_bot.models import Conversation


class ConsultSession(models.Model):
    STATUS_CHOICES = [
        ("queued", "In Queue"),
        ("active", "Active"),
        ("closed", "Closed"),
        ("missed", "Missed / No Doctor Available"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.OneToOneField(
        Conversation, on_delete=models.CASCADE, related_name="consult"
    )
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="consult_sessions")
    doctor = models.ForeignKey(
        PlatformUser, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="consult_sessions"
    )  # null until doctor is assigned

    symptoms = models.TextField(blank=True)  # collected from WhatsApp before routing
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="queued")
    queue_position = models.PositiveIntegerField(default=0)

    # Doctor's notes — saved to patient record, visible on web dashboard
    clinical_notes = models.TextField(blank=True)
    prescription = models.TextField(blank=True)  # plain text for MVP, PDF later

    queued_at = models.DateTimeField(auto_now_add=True)
    assigned_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "consult_session"
        ordering = ["-queued_at"]

    def __str__(self):
        return f"Consult({self.patient.alias}, dr={self.doctor}, {self.status})"

    @property
    def duration_minutes(self):
        if self.started_at and self.ended_at:
            return int((self.ended_at - self.started_at).total_seconds() / 60)
        return None
