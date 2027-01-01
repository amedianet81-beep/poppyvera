import hashlib
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible

from apps.branches.models import Branch
from apps.businesses.models import Business, Storefront
from apps.inventory.models import Item


@deconstructible
class PrivatePaymentProofStorage(FileSystemStorage):
    """Filesystem storage with no URL representation for private proofs."""

    def __init__(self):
        super().__init__(location=settings.PRIVATE_MEDIA_ROOT, base_url="")

    def url(self, name):
        raise ValueError("Payment proofs do not have public URLs.")


payment_proof_storage = PrivatePaymentProofStorage()


def payment_proof_upload(instance, filename):
    return f"guest_payment_proofs/{instance.order_id}/{uuid.uuid4().hex}"


class GuestOrder(models.Model):
    class OrderStatus(models.TextChoices):
        PENDING_RESERVATION = "pending_reservation", "Pending reservation"
        RESERVED = "reserved", "Reserved"
        AWAITING_PAYMENT = "awaiting_payment", "Awaiting payment"
        PAYMENT_UNDER_REVIEW = "payment_under_review", "Payment under review"
        CONFIRMED = "confirmed", "Confirmed"
        PROCESSING = "processing", "Processing"
        OUT_FOR_DELIVERY = "out_for_delivery", "Out for delivery"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"
        EXPIRED = "expired", "Expired"
        REJECTED = "rejected", "Rejected"

    class PaymentStatus(models.TextChoices):
        UNPAID = "unpaid", "Unpaid"
        PROOF_SUBMITTED = "proof_submitted", "Proof submitted"
        UNDER_REVIEW = "under_review", "Under review"
        PAID = "paid", "Paid"
        REJECTED = "rejected", "Rejected"
        REFUNDED = "refunded", "Refunded"
        NOT_REQUIRED = "not_required", "Not required"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="guest_orders")
    storefront = models.ForeignKey(Storefront, on_delete=models.PROTECT, related_name="guest_orders")
    fulfillment_branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="guest_orders")
    order_number = models.CharField(max_length=50)
    idempotency_key = models.CharField(max_length=100)
    customer_name = models.CharField(max_length=200)
    customer_phone = models.CharField(max_length=30)
    customer_phone_hash = models.CharField(max_length=64, db_index=True)
    delivery_address = models.TextField()
    order_note = models.TextField(blank=True, default="")
    currency_code = models.CharField(max_length=3)
    subtotal = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(0)])
    delivery_fee = models.DecimalField(max_digits=14, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    total = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(0)])
    order_status = models.CharField(max_length=30, choices=OrderStatus.choices, default=OrderStatus.PENDING_RESERVATION)
    payment_status = models.CharField(max_length=20, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID)
    expires_at = models.DateTimeField()
    cancelled_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    tracking_secret_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["business", "order_number"], name="guest_order_number_per_business"),
            models.UniqueConstraint(fields=["business", "idempotency_key"], name="guest_order_idempotency_per_business"),
            models.CheckConstraint(condition=models.Q(subtotal__gte=0), name="guest_order_subtotal_nonnegative"),
            models.CheckConstraint(condition=models.Q(delivery_fee__gte=0), name="guest_order_delivery_fee_nonnegative"),
            models.CheckConstraint(condition=models.Q(total__gte=0), name="guest_order_total_nonnegative"),
        ]
        indexes = [models.Index(fields=["business", "order_status", "created_at"], name="guest_order_status_idx")]

    def clean(self):
        errors = {}
        if self.storefront_id and self.business_id and self.storefront.business_id != self.business_id:
            errors["storefront"] = "Storefront must belong to the order business."
        if self.fulfillment_branch_id and self.business_id and self.fulfillment_branch.business_id != self.business_id:
            errors["fulfillment_branch"] = "Fulfillment branch must belong to the order business."
        if self.storefront_id and self.fulfillment_branch_id and self.storefront.fulfillment_branch_id != self.fulfillment_branch_id:
            errors["fulfillment_branch"] = "Fulfillment branch must match the storefront branch."
        if errors:
            raise ValidationError(errors)

    @staticmethod
    def hash_lookup(value):
        return hashlib.sha256(value.strip().encode()).hexdigest()


class GuestOrderItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(GuestOrder, on_delete=models.CASCADE, related_name="items")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="guest_order_items")
    item_name = models.CharField(max_length=200)
    item_code = models.CharField(max_length=50)
    quantity = models.DecimalField(max_digits=14, decimal_places=3, validators=[MinValueValidator(0)])
    unit_price = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(0)])
    line_total = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(0)])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["order", "item"], name="guest_order_item_once"),
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="guest_order_item_quantity_positive"),
            models.CheckConstraint(condition=models.Q(unit_price__gte=0), name="guest_order_item_price_nonnegative"),
            models.CheckConstraint(condition=models.Q(line_total__gte=0), name="guest_order_item_total_nonnegative"),
        ]

    def clean(self):
        if self.order_id and self.item_id and self.order.business_id != self.item.business_id:
            raise ValidationError({"item": "Item must belong to the order business."})


class GuestOrderPayment(models.Model):
    class PaymentMethod(models.TextChoices):
        COD = "COD", "Cash on delivery"
        BANK_TRANSFER = "BANK_TRANSFER", "Bank transfer"

    class PaymentStatus(models.TextChoices):
        SUBMITTED = "submitted", "Submitted"
        UNDER_REVIEW = "under_review", "Under review"
        PAID = "paid", "Paid"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(GuestOrder, on_delete=models.PROTECT, related_name="payments")
    payment_method = models.CharField(max_length=20, choices=PaymentMethod.choices)
    payment_status = models.CharField(max_length=20, choices=PaymentStatus.choices, default=PaymentStatus.SUBMITTED)
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(0)])
    transfer_reference = models.CharField(max_length=100, blank=True, default="")
    bank_name = models.CharField(max_length=100, blank=True, default="")
    proof_file = models.FileField(storage=payment_proof_storage, upload_to=payment_proof_upload, blank=True, null=True)
    proof_sha256 = models.CharField(max_length=64, blank=True, default="")
    submitted_at = models.DateTimeField(auto_now_add=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="verified_guest_order_payments")
    rejection_reason = models.TextField(blank=True, default="")
    idempotency_key = models.CharField(max_length=100)
    request_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["order", "idempotency_key"], name="guest_payment_idempotency_per_order"),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="guest_payment_amount_positive"),
        ]

    def clean(self):
        if self.payment_method == self.PaymentMethod.COD and self.proof_file:
            raise ValidationError({"proof_file": "COD payments cannot include bank-transfer proof."})


class StockReservation(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        CONSUMED = "consumed", "Consumed"
        RELEASED = "released", "Released"
        EXPIRED = "expired", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(GuestOrder, on_delete=models.PROTECT, related_name="reservations")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="guest_stock_reservations")
    fulfillment_branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="guest_stock_reservations")
    quantity = models.DecimalField(max_digits=14, decimal_places=3, validators=[MinValueValidator(0)])
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    expires_at = models.DateTimeField()
    released_at = models.DateTimeField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["order", "item", "fulfillment_branch"], name="guest_reservation_per_order_item_branch"),
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="guest_reservation_quantity_positive"),
        ]

    def clean(self):
        errors = {}
        if self.order_id and self.item_id and self.order.business_id != self.item.business_id:
            errors["item"] = "Item must belong to the order business."
        if self.order_id and self.fulfillment_branch_id and self.order.fulfillment_branch_id != self.fulfillment_branch_id:
            errors["fulfillment_branch"] = "Branch must match the order fulfillment branch."
        if self.fulfillment_branch_id and self.item_id and self.fulfillment_branch.business_id != self.item.business_id:
            errors["fulfillment_branch"] = "Branch must belong to the item business."
        if errors:
            raise ValidationError(errors)
