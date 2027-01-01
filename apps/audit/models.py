
import uuid

from django.conf import settings
from django.db import models


class AuditLog(models.Model):

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    business = models.ForeignKey(
        "businesses.Business",
        on_delete=models.PROTECT,
        related_name="audit_logs",
        null=True,
        blank=True
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="audit_logs",
        null=True,
        blank=True
    )

    device = models.ForeignKey(
        "devices.Device",
        on_delete=models.PROTECT,
        related_name="audit_logs",
        null=True,
        blank=True
    )

    action = models.CharField(max_length=100)
    model_name = models.CharField(max_length=100, blank=True, default="")
    object_id = models.CharField(max_length=100, blank=True, default="")

    details = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["business", "-created_at"],
                name="audit_business_date_idx"
            ),
            models.Index(
                fields=["user", "-created_at"],
                name="audit_user_date_idx"
            )
        ]

    def __str__(self):
        return f"{self.action} - {self.created_at}"
