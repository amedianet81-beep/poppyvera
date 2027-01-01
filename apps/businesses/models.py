
import os
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


def business_logo_upload(instance, filename):
    extension = os.path.splitext(filename)[1].lower()
    return (
        f"business_logos/{instance.pk}/"
        f"{uuid.uuid4().hex}{extension}"
    )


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
        max_length=100,
        blank=True,
        default=""
    )

    email = models.EmailField(blank=True, default="")
    phone = models.CharField(max_length=30, blank=True, default="")
    website = models.URLField(blank=True, default="")

    address = models.TextField(blank=True, default="")
    logo = models.ImageField(
        upload_to=business_logo_upload,
        null=True,
        blank=True,
    )

    country_code = models.CharField(max_length=2, default="LK")
    timezone = models.CharField(max_length=50, default="Asia/Colombo")
    default_currency_code = models.CharField(max_length=3, default="LKR")

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Storefront(models.Model):
    business = models.OneToOneField(
        Business,
        on_delete=models.PROTECT,
        related_name="storefront",
    )
    public_slug = models.CharField(
        max_length=100,
        unique=True,
    )
    is_enabled = models.BooleanField(default=False)
    fulfillment_branch = models.ForeignKey(
        "branches.Branch",
        on_delete=models.PROTECT,
        related_name="storefronts",
    )
    public_description = models.TextField(blank=True, default="")
    public_address = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["public_slug"]

    def clean(self):
        super().clean()

        if (
            self.business_id
            and self.fulfillment_branch_id
            and self.business_id
            != self.fulfillment_branch.business_id
        ):
            raise ValidationError({
                "fulfillment_branch": (
                    "Fulfillment branch must belong to the same business."
                )
            })

        if (
            self.fulfillment_branch_id
            and not self.fulfillment_branch.is_active
        ):
            raise ValidationError({
                "fulfillment_branch": (
                    "Fulfillment branch must be active."
                )
            })

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.business.name} - {self.public_slug}"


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
