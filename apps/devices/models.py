
import uuid

from django.conf import settings
from django.db import models


class Device(models.Model):

    class DeviceType(models.TextChoices):
        ANDROID = "android", "Android"
        IOS = "ios", "iOS"
        WINDOWS = "windows", "Windows"
        WEB = "web", "Web"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    business = models.ForeignKey(
        "businesses.Business",
        on_delete=models.PROTECT,
        related_name="devices"
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="registered_devices"
    )

    device_name = models.CharField(max_length=150)
    device_type = models.CharField(
        max_length=20,
        choices=DeviceType.choices
    )

    device_identifier = models.CharField(
        max_length=255,
        unique=True
    )

    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["device_name"]

    def __str__(self):
        return f"{self.device_name} ({self.device_type})"
