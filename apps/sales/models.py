import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.branches.models import Branch
from apps.businesses.models import Business
from apps.customers.models import Customer
from apps.inventory.models import Item


class SaleInvoiceSequence(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.OneToOneField(
        Business,
        on_delete=models.PROTECT,
        related_name="sale_invoice_sequence",
    )
    next_number = models.PositiveBigIntegerField(default=1)


class Sale(models.Model):
    class Status(models.TextChoices):
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.ForeignKey(
        Business,
        on_delete=models.PROTECT,
        related_name="sales",
    )
    branch = models.ForeignKey(
        Branch,
        on_delete=models.PROTECT,
        related_name="sales",
    )
    customer = models.ForeignKey(
        Customer,
        on_delete=models.PROTECT,
        related_name="sales",
        null=True,
        blank=True,
    )
    invoice_number = models.CharField(max_length=50)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.COMPLETED,
    )
    sale_date = models.DateTimeField(default=timezone.now)
    subtotal = models.DecimalField(max_digits=14, decimal_places=2)
    discount_total = models.DecimalField(max_digits=14, decimal_places=2)
    total = models.DecimalField(max_digits=14, decimal_places=2)
    paid_total = models.DecimalField(max_digits=14, decimal_places=2)
    outstanding_balance = models.DecimalField(max_digits=14, decimal_places=2)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_sales",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-sale_date", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "invoice_number"],
                name="unique_sale_invoice_per_business",
            ),
            models.CheckConstraint(
                condition=models.Q(subtotal__gte=0),
                name="sale_subtotal_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(discount_total__gte=0),
                name="sale_discount_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(total__gte=0),
                name="sale_total_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(paid_total__gte=0),
                name="sale_paid_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(outstanding_balance__gte=0),
                name="sale_outstanding_nonnegative",
            ),
        ]
        indexes = [
            models.Index(
                fields=["business", "sale_date"],
                name="sale_business_date_idx",
            ),
            models.Index(
                fields=["business", "status", "sale_date"],
                name="sale_business_status_date_idx",
            ),
        ]

    def __str__(self):
        return self.invoice_number


class SaleItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="items")
    item = models.ForeignKey(
        Item,
        on_delete=models.PROTECT,
        related_name="sale_items",
    )
    item_name = models.CharField(max_length=200)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit_selling_price = models.DecimalField(max_digits=14, decimal_places=2)
    discount_amount = models.DecimalField(max_digits=14, decimal_places=2)
    line_total = models.DecimalField(max_digits=14, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0),
                name="sale_item_quantity_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(unit_selling_price__gte=0),
                name="sale_item_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(discount_amount__gte=0),
                name="sale_item_discount_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(line_total__gte=0),
                name="sale_item_total_nonnegative",
            ),
        ]


class SalePayment(models.Model):
    class PaymentMethod(models.TextChoices):
        CASH = "CASH", "Cash"
        CARD = "CARD", "Card"
        CREDIT = "CREDIT", "Credit"

    class CardBrand(models.TextChoices):
        VISA = "VISA", "Visa"
        MASTERCARD = "MASTERCARD", "Mastercard"
        OTHER = "OTHER", "Other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sale = models.ForeignKey(
        Sale,
        on_delete=models.CASCADE,
        related_name="payments",
    )
    payment_method = models.CharField(
        max_length=10,
        choices=PaymentMethod.choices,
    )
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    reference_number = models.CharField(max_length=100, blank=True, default="")
    amount_received = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
    )
    change_given = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )
    card_brand = models.CharField(
        max_length=20,
        choices=CardBrand.choices,
        blank=True,
        default="",
    )
    card_last_four = models.CharField(
        max_length=4,
        blank=True,
        default="",
    )
    transaction_reference = models.CharField(
        max_length=100,
        blank=True,
        default="",
    )
    terminal_slip_number = models.CharField(
        max_length=100,
        blank=True,
        default="",
    )
    credit_outstanding = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="sale_payment_amount_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(change_given__gte=0),
                name="sale_payment_change_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(credit_outstanding__gte=0),
                name="sale_payment_credit_outstanding_nonnegative",
            ),
        ]


class CustomerPaymentReceiptSequence(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.OneToOneField(
        Business,
        on_delete=models.PROTECT,
        related_name="customer_payment_receipt_sequence",
    )
    next_number = models.PositiveBigIntegerField(default=1)


class CustomerPaymentReceipt(models.Model):
    class PaymentMethod(models.TextChoices):
        CASH = "CASH", "Cash"
        CARD = "CARD", "Card"
        BANK_TRANSFER = "BANK_TRANSFER", "Bank Transfer"

    class CardBrand(models.TextChoices):
        VISA = "VISA", "Visa"
        MASTERCARD = "MASTERCARD", "Mastercard"
        OTHER = "OTHER", "Other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.ForeignKey(
        Business,
        on_delete=models.PROTECT,
        related_name="customer_payment_receipts",
    )
    branch = models.ForeignKey(
        Branch,
        on_delete=models.PROTECT,
        related_name="customer_payment_receipts",
    )
    customer = models.ForeignKey(
        Customer,
        on_delete=models.PROTECT,
        related_name="customer_payment_receipts",
    )
    receipt_number = models.CharField(max_length=50)
    payment_method = models.CharField(
        max_length=20,
        choices=PaymentMethod.choices,
    )
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    received_at = models.DateTimeField(default=timezone.now)
    amount_received = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
    )
    change_given = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )
    card_brand = models.CharField(
        max_length=20,
        choices=CardBrand.choices,
        blank=True,
        default="",
    )
    card_last_four = models.CharField(
        max_length=4,
        blank=True,
        default="",
    )
    bank_name = models.CharField(max_length=100, blank=True, default="")
    transfer_reference = models.CharField(
        max_length=100,
        blank=True,
        default="",
    )
    idempotency_key = models.CharField(max_length=100)
    request_hash = models.CharField(max_length=64)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_customer_payment_receipts",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "receipt_number"],
                name="unique_credit_receipt_per_business",
            ),
            models.UniqueConstraint(
                fields=["business", "idempotency_key"],
                name="unique_credit_receipt_idempotency",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="credit_receipt_amount_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(change_given__gte=0),
                name="credit_receipt_change_nonnegative",
            ),
        ]
        indexes = [
            models.Index(
                fields=["business", "customer", "received_at"],
                name="credit_receipt_cust_date_idx",
            ),
            models.Index(
                fields=["business", "branch", "received_at"],
                name="credit_receipt_branch_date_idx",
            ),
        ]

    def __str__(self):
        return self.receipt_number


class CustomerPaymentAllocation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    receipt = models.ForeignKey(
        CustomerPaymentReceipt,
        on_delete=models.PROTECT,
        related_name="allocations",
    )
    sale = models.ForeignKey(
        Sale,
        on_delete=models.PROTECT,
        related_name="credit_payment_allocations",
    )
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["receipt", "sale"],
                name="unique_credit_receipt_sale_allocation",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="credit_allocation_amount_positive",
            ),
        ]
