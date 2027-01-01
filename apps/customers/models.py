import uuid

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from apps.businesses.models import Business


class CustomerCodeSequence(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.OneToOneField(Business, on_delete=models.PROTECT, related_name="customer_code_sequence")
    next_number = models.PositiveBigIntegerField(default=1)


class Customer(models.Model):
    class CustomerType(models.TextChoices):
        INDIVIDUAL = "individual", "Individual"
        COMPANY = "company", "Company"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="customers")
    customer_code = models.CharField(max_length=50)
    name = models.CharField(max_length=200)
    customer_type = models.CharField(max_length=20, choices=CustomerType.choices, default=CustomerType.INDIVIDUAL)
    phone_number = models.CharField(max_length=30, blank=True, default="")
    alternative_phone_number = models.CharField(max_length=30, blank=True, default="")
    email = models.EmailField(blank=True, default="")
    address = models.TextField(blank=True, default="")
    business_registration_number = models.CharField(max_length=100, blank=True, default="")
    credit_limit = models.DecimalField(max_digits=14, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "customer_code"]
        constraints = [models.UniqueConstraint(fields=["business", "customer_code"], name="unique_customer_code_per_business")]
        indexes = [models.Index(fields=["business", "is_active", "name"], name="cust_business_active_name_idx")]

    def __str__(self):
        return f"{self.customer_code} - {self.name}"
