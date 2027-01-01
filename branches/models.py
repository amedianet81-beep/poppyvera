
import uuid

from django.core.exceptions import ValidationError
from django.db import models


class Branch(models.Model):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    business = models.ForeignKey(
        "businesses.Business",
        on_delete=models.PROTECT,
        related_name="branches"
    )

    branch_code = models.CharField(max_length=30)
    name = models.CharField(max_length=200)

    phone = models.CharField(max_length=30, blank=True, default="")
    email = models.EmailField(blank=True, default="")
    address = models.TextField(blank=True, default="")

    is_head_office = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "branch_code"],
                name="unique_business_branch_code"
            )
        ]

    def __str__(self):
        return f"{self.business.name} - {self.name}"


class BranchMembership(models.Model):
    membership = models.ForeignKey(
        "businesses.BusinessMembership",
        on_delete=models.PROTECT,
        related_name="branch_assignments"
    )

    branch = models.ForeignKey(
        Branch,
        on_delete=models.PROTECT,
        related_name="staff_memberships"
    )

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["membership", "branch"],
                name="unique_membership_branch"
            )
        ]

    def clean(self):
        super().clean()

        if (
            self.membership_id
            and self.branch_id
            and self.membership.business_id != self.branch.business_id
        ):
            raise ValidationError(
                "Membership and branch must belong to the same business."
            )

    def __str__(self):
        return f"{self.membership.user} - {self.branch.name}"
