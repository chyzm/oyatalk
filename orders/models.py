import uuid
from django.db import models
from patients.models import Patient
from tenants.models import Tenant
from whatsapp_bot.models import Conversation


class MedicationOrder(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("confirmed", "Confirmed by Pharmacy"),
        ("preparing", "Being Prepared"),
        ("ready", "Ready for Pickup"),
        ("dispatched", "Dispatched"),
        ("delivered", "Delivered"),
        ("cancelled", "Cancelled"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.OneToOneField(
        Conversation, on_delete=models.CASCADE, related_name="order"
    )
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="orders")
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="orders")

    # Items as JSON list: [{"name": "Paracetamol", "quantity": 2, "unit": "strips"}, ...]
    items = models.JSONField(default=list)
    notes = models.TextField(blank=True)  # any special instructions from patient

    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="pending")
    total_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    # Delivery info (future)
    delivery_address = models.TextField(blank=True)
    delivery_type = models.CharField(
        max_length=16,
        choices=[("pickup", "Pickup"), ("delivery", "Delivery")],
        default="pickup"
    )

    ordered_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "medication_order"
        ordering = ["-ordered_at"]

    def __str__(self):
        return f"Order({self.patient.alias}, {self.status}, {self.ordered_at:%Y-%m-%d})"

    @property
    def item_summary(self) -> str:
        return ", ".join(
            f"{i.get('name')} x{i.get('quantity', 1)}" for i in self.items
        )


class OrderStatusUpdate(models.Model):
    """Audit log of every status change — sent as WA message to patient."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(MedicationOrder, on_delete=models.CASCADE, related_name="status_updates")
    from_status = models.CharField(max_length=16)
    to_status = models.CharField(max_length=16)
    updated_by = models.ForeignKey(
        "tenants.PlatformUser", on_delete=models.SET_NULL, null=True, blank=True
    )
    note = models.TextField(blank=True)
    wa_notified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "order_status_update"
        ordering = ["created_at"]

    def __str__(self):
        return f"StatusUpdate({self.order.patient.alias}, {self.from_status}→{self.to_status})"
