import uuid
from django.db import models
from patients.models import Patient
from tenants.models import Tenant


class Conversation(models.Model):
    TYPE_CHOICES = [
        ("order", "Medication Order"),
        ("consult", "Doctor Consultation"),
        ("registration", "Registration"),
        ("unknown", "Unknown"),
    ]
    STATE_CHOICES = [
        # Shared states
        ("greeting", "Greeting"),
        ("collecting_name", "Collecting Name"),
        ("collecting_email", "Collecting Email"),
        ("collecting_location", "Collecting Location"),
        ("menu", "Showing Menu"),
        # Order states
        ("collecting_items", "Collecting Items"),
        ("confirming_order", "Confirming Order"),
        ("order_placed", "Order Placed"),
        # Consult states
        ("collecting_symptoms", "Collecting Symptoms"),
        ("queued", "In Queue"),
        ("consulting", "Consulting"),
        ("consult_closed", "Consultation Closed"),
        # Terminal
        ("closed", "Closed"),
        ("idle", "Idle"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="conversations")
    tenant = models.ForeignKey(
        Tenant, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="conversations"
    )  # null until routed
    type = models.CharField(max_length=16, choices=TYPE_CHOICES, default="unknown")
    state = models.CharField(max_length=30, choices=STATE_CHOICES, default="greeting")

    # Temporary scratch space for in-progress data (e.g. items being collected)
    context = models.JSONField(default=dict, blank=True)

    started_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "conversation"
        ordering = ["-updated_at"]
        get_latest_by = "updated_at"

    def __str__(self):
        return f"Conv({self.patient.alias}, {self.type}, {self.state})"

    def transition(self, new_state: str):
        self.state = new_state
        self.save(update_fields=["state", "updated_at"])


class Message(models.Model):
    DIRECTION = [
        ("inbound", "Inbound"),   # patient → platform
        ("outbound", "Outbound"), # platform → patient
    ]
    MSG_TYPE = [
        ("text", "Text"),
        ("interactive", "Interactive (button/list)"),
        ("location", "Location"),
        ("image", "Image"),
        ("audio", "Audio"),
        ("template", "Template"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    direction = models.CharField(max_length=10, choices=DIRECTION)
    msg_type = models.CharField(max_length=16, choices=MSG_TYPE, default="text")

    content = models.TextField()              # text content or description
    payload = models.JSONField(default=dict, blank=True)  # full raw WA payload
    wa_message_id = models.CharField(max_length=128, blank=True, db_index=True)

    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "message"
        ordering = ["sent_at"]

    def __str__(self):
        return f"Msg({self.direction}, {self.conversation.patient.alias}, {self.sent_at:%H:%M})"
