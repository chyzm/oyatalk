import uuid
from django.db import models


class AdminAuditLog(models.Model):
    """
    Every sensitive admin action is logged here.
    Especially: viewing real WA numbers, approving/rejecting KYC,
    suspending tenants, accessing call recordings.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    admin = models.ForeignKey(
        "tenants.PlatformUser", on_delete=models.SET_NULL,
        null=True, related_name="audit_logs"
    )
    action = models.CharField(max_length=80, db_index=True)
    detail = models.TextField(blank=True)
    obj_type = models.CharField(max_length=40, blank=True)
    obj_id = models.CharField(max_length=64, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "admin_audit_log"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.admin} → {self.action} @ {self.created_at:%Y-%m-%d %H:%M}"
