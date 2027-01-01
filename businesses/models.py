
import uuid

from django.conf import settings
from django.db import models


class Business(models.Model):

    class BusinessType(models.TextChoices):
        RETAIL = "retail", "Retail"
        WHOLESALE = "wholesale", "Wholesale"
        SERVICE = "service", "Service"
        MIXED = "mixed", "Mixed"
        ONLINE = "online", "Online"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    name = models.CharField(max_length=200)
    legal_name = models.CharField(max_length=250, blank=True, default="")
    business_type = models.CharField(
        max_length=20,
        choices=BusinessType.choices,
        default=BusinessType.RETAIL
    )

    registration_number = models.CharField(
        max_length=100, blank=True, default=""
    )

    email = models.EmailField(blank=True, default="")
    phone = models.CharField(max_length=30, blank=True, default="")
    website = models.URLField(blank=True, default="")


    address = models.TextField(blank=True, default="")
    country_code = models.CharField(max_length=2, default="LK")
    timezone = models.CharField(max_length=50, default="Asia/Colombo")

    default_currency_code = models.CharField(
        max_length=3, default="LKR"
    )

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class BusinessMembership(models.Model):

    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        ADMIN = "admin", "Administrator"
        MANAGER = "manager", "Manager"
        ACCOUNTANT = "accountant", "Accountant"
        SALES_MANAGER = "sales_manager", "Sales Manager"
        SALES_REP = "sales_rep", "Sales Representative"
        CASHIER = "cashier", "Cashier"
        VIEWER = "viewer", "Viewer"

    class Status(models.TextChoices):
        INVITED = "invited", "Invited"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    business = models.ForeignKey(
        Business,
        on_delete=models.PROTECT,
        related_name="memberships"
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="business_memberships"
    )

    role = models.CharField(
        max_length=30,
        choices=Role.choices,
        default=Role.VIEWER
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.INVITED
    )

    invited_at = models.DateTimeField(auto_now_add=True)
    joined_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["business", "user"],
                name="unique_business_user_membership"
            )
        ]

    def __str__(self):
        return f"{self.user} - {self.business} ({self.role})"
