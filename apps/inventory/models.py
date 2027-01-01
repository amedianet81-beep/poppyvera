
import uuid
from pathlib import Path

from django.db import models
from apps.businesses.models import Business
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.businesses.models import Business
from apps.branches.models import Branch


def item_image_upload(instance, filename):
    suffix = Path(filename).suffix.lower()
    return (
        f"item_images/{instance.business_id}/{instance.id}/"
        f"{uuid.uuid4()}{suffix}"
    )

class ItemCategory(models.Model):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    business = models.ForeignKey(
        Business,
        on_delete=models.PROTECT,
        related_name="item_categories"
    )

    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_itemcategory"
        constraints = [
            models.UniqueConstraint(
                fields=["business", "name"],
                name="unique_item_category_per_business"
            )
        ]
        ordering = ["name"]

    def __str__(self):
        return self.name


class UnitOfMeasure(models.Model):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    business = models.ForeignKey(
        Business,
        on_delete=models.PROTECT,
        related_name="units_of_measure"
    )

    name = models.CharField(max_length=100)
    abbreviation = models.CharField(max_length=20)
    decimal_places = models.PositiveSmallIntegerField(default=2)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_unitofmeasure"
        constraints = [
            models.UniqueConstraint(
                fields=["business", "abbreviation"],
                name="unique_unit_abbreviation_per_business"
            )
        ]
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.abbreviation})"


class ItemCodeSequence(models.Model):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    business = models.OneToOneField(
        Business,
        on_delete=models.PROTECT,
        related_name="item_code_sequence",
    )

    next_number = models.PositiveBigIntegerField(default=1)


class Item(models.Model):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    business = models.ForeignKey(
        Business,
        on_delete=models.PROTECT,
        related_name="items"
    )

    item_code = models.CharField(max_length=50)
    barcode = models.CharField(
        max_length=100,
        blank=True,
        null=True
    )

    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)

    category = models.ForeignKey(
        ItemCategory,
        on_delete=models.PROTECT,
        related_name="items"
    )

    unit = models.ForeignKey(
        UnitOfMeasure,
        on_delete=models.PROTECT,
        related_name="items"
    )

    cost_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0
    )

    selling_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0
    )

    wholesale_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0
    )

    minimum_stock = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        default=0
    )

    main_image = models.ImageField(
        upload_to=item_image_upload,
        null=True,
        blank=True,
    )

    additional_image = models.ImageField(
        upload_to=item_image_upload,
        null=True,
        blank=True,
    )

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_item"
        constraints = [
            models.UniqueConstraint(
                fields=["business", "item_code"],
                name="unique_item_code_per_business"
            ),
            models.UniqueConstraint(
                fields=["business", "barcode"],
                condition=(
                    models.Q(barcode__isnull=False)
                    & ~models.Q(barcode="")
                ),
                name="unique_item_barcode_per_business"
            ),
        ]
        ordering = ["name"]

    def __str__(self):
        return f"{self.item_code} - {self.name}"


class ItemCodeReservation(models.Model):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
    )

    business = models.ForeignKey(
        Business,
        on_delete=models.PROTECT,
        related_name="item_code_reservations",
    )

    code = models.CharField(max_length=50)
    created_at = models.DateTimeField(auto_now_add=True)
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["business", "code"],
                name="unique_item_code_reservation_per_business",
            ),
        ]

class StockBalance(models.Model):
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    item = models.ForeignKey(
        Item,
        on_delete=models.PROTECT,
        related_name="stock_balances"
    )

    branch = models.ForeignKey(
        Branch,
        on_delete=models.PROTECT,
        related_name="stock_balances"
    )

    quantity = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        default=0
    )

    reserved_quantity = models.DecimalField(
        max_digits=14,
        decimal_places=3,
        default=0
    )

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_stockbalance"
        constraints = [
            models.UniqueConstraint(
                fields=["item", "branch"],
                name="unique_stock_per_item_branch"
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gte=0),
                name="stock_quantity_nonnegative"
            ),
            models.CheckConstraint(
                condition=models.Q(reserved_quantity__gte=0),
                name="stock_reserved_nonnegative"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    reserved_quantity__lte=models.F("quantity")
                ),
                name="stock_reserved_not_exceed_quantity"
            ),
        ]

    @property
    def available_quantity(self):
        return self.quantity - self.reserved_quantity

    def clean(self):
        super().clean()

        if (
            self.item_id
            and self.branch_id
            and self.item.business_id != self.branch.business_id
        ):
            raise ValidationError(
                "Item and branch must belong to the same business."
            )

    def __str__(self):
        return f"{self.item.name} - {self.branch.name}: {self.quantity}"


class StockMovement(models.Model):

    class MovementType(models.TextChoices):
        OPENING = "OPENING", "Opening Stock"
        PURCHASE = "PURCHASE", "Purchase"
        SALE = "SALE", "Sale"
        SALE_RETURN = "SALE_RETURN", "Sales Return"
        PURCHASE_RETURN = "PURCHASE_RETURN", "Purchase Return"
        TRANSFER_IN = "TRANSFER_IN", "Transfer In"
        TRANSFER_OUT = "TRANSFER_OUT", "Transfer Out"
        ADJUSTMENT_IN = "ADJUSTMENT_IN", "Adjustment In"
        ADJUSTMENT_OUT = "ADJUSTMENT_OUT", "Adjustment Out"

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False
    )

    transaction_id = models.UUIDField(
        default=uuid.uuid4,
        db_index=True
    )

    item = models.ForeignKey(
        Item,
        on_delete=models.PROTECT,
        related_name="stock_movements"
    )

    branch = models.ForeignKey(
        Branch,
        on_delete=models.PROTECT,
        related_name="stock_movements"
    )

    movement_type = models.CharField(
        max_length=20,
        choices=MovementType.choices
    )

    quantity = models.DecimalField(
        max_digits=14,
        decimal_places=3
    )

    stock_before = models.DecimalField(
        max_digits=14,
        decimal_places=3
    )

    stock_after = models.DecimalField(
        max_digits=14,
        decimal_places=3
    )

    reference_number = models.CharField(
        max_length=100,
        blank=True,
        default=""
    )

    notes = models.TextField(blank=True, default="")

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="stock_movements"
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "inventory_stockmovement"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0),
                name="stock_movement_quantity_positive"
            ),
        ]
        indexes = [
            models.Index(
                fields=["branch", "item", "created_at"],
                name="stock_branch_item_date_idx"
            ),
            models.Index(
                fields=["transaction_id", "movement_type"],
                name="stock_transaction_type_idx"
            ),
        ]

    def clean(self):
        super().clean()

        if (
            self.item_id
            and self.branch_id
            and self.item.business_id != self.branch.business_id
        ):
            raise ValidationError(
                "Item and branch must belong to the same business."
            )

        if (
            self.stock_before is not None
            and self.stock_after is not None
        ):
            if self.movement_type in [
                self.MovementType.OPENING,
                self.MovementType.PURCHASE,
                self.MovementType.SALE_RETURN,
                self.MovementType.TRANSFER_IN,
                self.MovementType.ADJUSTMENT_IN,
            ]:
                expected = self.stock_before + self.quantity
            else:
                expected = self.stock_before - self.quantity

            if expected != self.stock_after:
                raise ValidationError(
                    "Stock after must match the movement calculation."
                )

    def __str__(self):
        return (
            f"{self.item.name} - {self.movement_type} "
            f"- {self.quantity}"
        )
