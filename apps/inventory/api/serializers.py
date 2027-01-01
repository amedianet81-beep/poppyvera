
from rest_framework import serializers
from PIL import Image, UnidentifiedImageError
from decimal import Decimal
from django.db import transaction
from django.utils import timezone
    
from apps.inventory.models import (
    Item,
    ItemCategory,
    ItemCodeReservation,
    StockBalance,
    StockMovement,
    UnitOfMeasure,
)
from apps.branches.models import Branch
from apps.inventory.services import allocate_item_code


class ItemCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = ItemCategory
        fields = [
            "id",
            "business",
            "name",
            "description",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "business",
            "created_at",
            "updated_at",
        ]

    def validate_name(self, value):
        return value.strip()


class UnitOfMeasureSerializer(serializers.ModelSerializer):
    class Meta:
        model = UnitOfMeasure
        fields = [
            "id",
            "business",
            "name",
            "abbreviation",
            "decimal_places",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "business",
            "created_at",
            "updated_at",
        ]

    def validate_name(self, value):
        return value.strip()

    def validate_abbreviation(self, value):
        return value.strip().upper()


class ItemSerializer(serializers.ModelSerializer):
    item_code = serializers.CharField(
        required=False,
        allow_blank=False,
        max_length=50,
    )
    auto_generate_item_code = serializers.BooleanField(
        required=False,
        write_only=True,
    )
    item_code_reservation = serializers.UUIDField(
        required=False,
        allow_null=True,
        write_only=True,
    )
    main_image = serializers.ImageField(
        required=False,
        allow_null=True,
    )
    additional_image = serializers.ImageField(
        required=False,
        allow_null=True,
    )

    class Meta:
        model = Item
        fields = [
            "id",
            "business",
            "item_code",
            "auto_generate_item_code",
            "item_code_reservation",
            "barcode",
            "name",
            "description",
            "category",
            "unit",
            "cost_price",
            "selling_price",
            "wholesale_price",
            "minimum_stock",
            "main_image",
            "additional_image",
            "is_active",
            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "business",
            "created_at",
            "updated_at",
        ]

    def validate_item_code(self, value):
        return value.strip().upper()

    def validate_barcode(self, value):
        if value:
            return value.strip()
        return None

    def _validate_item_image(self, value):
        if value is None:
            return value

        max_size = 5 * 1024 * 1024
        if value.size > max_size:
            raise serializers.ValidationError(
                "Image size cannot exceed 5 MB."
            )

        content_type = getattr(value, "content_type", "")
        if content_type and content_type not in {
            "image/jpeg",
            "image/png",
            "image/webp",
        }:
            raise serializers.ValidationError(
                "Only JPEG, PNG and WebP images are supported."
            )

        try:
            with Image.open(value) as image:
                image_format = image.format
                image.verify()
        except (UnidentifiedImageError, OSError):
            raise serializers.ValidationError(
                "The uploaded file is not a valid image."
            )

        value.seek(0)
        if image_format not in {"JPEG", "PNG", "WEBP"}:
            raise serializers.ValidationError(
                "Only JPEG, PNG and WebP images are supported."
            )
        return value

    def validate_main_image(self, value):
        return self._validate_item_image(value)

    def validate_additional_image(self, value):
        return self._validate_item_image(value)

    def validate_name(self, value):
        return value.strip()

    def validate(self, attrs):
        business = self.context["view"].get_business()

        if self.instance is not None and (
            attrs.get("auto_generate_item_code")
            or attrs.get("item_code_reservation")
        ):
            raise serializers.ValidationError({
                "item_code": "Automatic item codes can only be requested when creating an item."
            })

        item_code = attrs.get("item_code")
        if item_code:
            duplicate_codes = Item.objects.filter(
                business=business,
                item_code=item_code,
            )
            if self.instance is not None:
                duplicate_codes = duplicate_codes.exclude(pk=self.instance.pk)
            if duplicate_codes.exists():
                raise serializers.ValidationError({
                    "item_code": "An item with this code already exists for this business."
                })

        barcode = attrs.get("barcode", serializers.empty)
        if barcode not in (serializers.empty, None, ""):
            duplicate_barcodes = Item.objects.filter(
                business=business,
                barcode=barcode,
            )
            if self.instance is not None:
                duplicate_barcodes = duplicate_barcodes.exclude(pk=self.instance.pk)
            if duplicate_barcodes.exists():
                raise serializers.ValidationError({
                    "barcode": "An item with this barcode already exists for this business."
                })

        category = attrs.get(
            "category",
            getattr(self.instance, "category", None)
        )
        unit = attrs.get(
            "unit",
            getattr(self.instance, "unit", None)
        )

        if category:
            if category.business_id != business.id:
                raise serializers.ValidationError({
                    "category": "Selected category belongs to another business."
                })

            if not category.is_active:
                raise serializers.ValidationError({
                    "category": "Selected category is inactive."
                })

        if unit:
            if unit.business_id != business.id:
                raise serializers.ValidationError({
                    "unit": "Selected unit belongs to another business."
                })

            if not unit.is_active:
                raise serializers.ValidationError({
                    "unit": "Selected unit is inactive."
                })

        return attrs

    @transaction.atomic
    def create(self, validated_data):
        auto_generate = validated_data.pop("auto_generate_item_code", False)
        reservation_id = validated_data.pop("item_code_reservation", None)
        business = validated_data["business"]

        reservation = None
        if reservation_id is not None:
            reservation = ItemCodeReservation.objects.select_for_update().filter(
                pk=reservation_id,
                business=business,
                consumed_at__isnull=True,
            ).first()
            if reservation is None:
                raise serializers.ValidationError({
                    "item_code": "The item code reservation is invalid or has already been used."
                })
            validated_data["item_code"] = reservation.code
        elif auto_generate or not validated_data.get("item_code"):
            validated_data["item_code"] = allocate_item_code(business)

        item = Item.objects.create(**validated_data)

        if reservation is not None:
            reservation.consumed_at = timezone.now()
            reservation.save(update_fields=["consumed_at"])

        return item

    @transaction.atomic
    def update(self, instance, validated_data):
        old_main = instance.main_image.name if instance.main_image else None
        old_additional = (
            instance.additional_image.name
            if instance.additional_image
            else None
        )

        item = super().update(instance, validated_data)

        new_main = item.main_image.name if item.main_image else None
        new_additional = (
            item.additional_image.name if item.additional_image else None
        )

        def delete_old_file(old_name, new_name):
            if old_name and old_name != new_name:
                item.main_image.storage.delete(old_name)

        transaction.on_commit(
            lambda: delete_old_file(old_main, new_main)
        )
        transaction.on_commit(
            lambda: delete_old_file(old_additional, new_additional)
        )

        return item

class StockBalanceSerializer(serializers.ModelSerializer):
    item_name = serializers.CharField(source="item.name", read_only=True)
    item_code = serializers.CharField(source="item.item_code", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    available_quantity = serializers.DecimalField(
        max_digits=14,
        decimal_places=3,
        read_only=True,
    )

    class Meta:
        model = StockBalance
        fields = [
            "id",
            "item",
            "item_code",
            "item_name",
            "branch",
            "branch_name",
            "quantity",
            "reserved_quantity",
            "available_quantity",
            "updated_at",
        ]
        read_only_fields = fields


class StockMovementSerializer(serializers.ModelSerializer):
    item_name = serializers.CharField(source="item.name", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    created_by_email = serializers.EmailField(
        source="created_by.email",
        read_only=True,
    )

    class Meta:
        model = StockMovement
        fields = [
            "id",
            "transaction_id",
            "item",
            "item_name",
            "branch",
            "branch_name",
            "movement_type",
            "quantity",
            "stock_before",
            "stock_after",
            "reference_number",
            "notes",
            "created_by",
            "created_by_email",
            "created_at",
        ]
        read_only_fields = fields


class StockTransactionRequestSerializer(serializers.Serializer):
    movement_type = serializers.ChoiceField(
        choices=[
            ("OPENING", "Opening Stock"),
            ("PURCHASE", "Purchase"),
            ("SALE", "Sale"),
            ("SALE_RETURN", "Sales Return"),
            ("PURCHASE_RETURN", "Purchase Return"),
            ("ADJUSTMENT_IN", "Adjustment In"),
            ("ADJUSTMENT_OUT", "Adjustment Out"),
            ("TRANSFER", "Branch Transfer"),
        ]
    )

    item = serializers.PrimaryKeyRelatedField(
        queryset=Item.objects.all()
    )

    branch = serializers.PrimaryKeyRelatedField(
        queryset=Branch.objects.all()
    )

    destination_branch = serializers.PrimaryKeyRelatedField(
        queryset=Branch.objects.all(),
        required=False,
        allow_null=True,
    )

    quantity = serializers.DecimalField(
        max_digits=14,
        decimal_places=3,
        min_value=Decimal("0.001"),
    )

    reference_number = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
    )

    notes = serializers.CharField(
        required=False,
        allow_blank=True,
    )

    def validate(self, attrs):
        business = self.context["view"].get_business()

        item = attrs["item"]
        branch = attrs["branch"]
        destination = attrs.get("destination_branch")

        if item.business_id != business.id:
            raise serializers.ValidationError({
                "item": "Item belongs to another business."
            })

        if not item.is_active:
            raise serializers.ValidationError({
                "item": "Selected item is inactive."
            })

        if branch.business_id != business.id or not branch.is_active:
            raise serializers.ValidationError({
                "branch": "Invalid or inactive branch."
            })

        self.context["view"].check_branch_access(branch)

        if attrs["movement_type"] == "TRANSFER":
            if not destination:
                raise serializers.ValidationError({
                    "destination_branch": "Destination branch is required."
                })

            if destination.business_id != business.id or not destination.is_active:
                raise serializers.ValidationError({
                    "destination_branch": "Invalid or inactive destination branch."
                })

            self.context["view"].check_branch_access(destination)

            if destination.id == branch.id:
                raise serializers.ValidationError({
                    "destination_branch": "Source and destination must be different."
                })

        elif destination:
            raise serializers.ValidationError({
                "destination_branch": "Only transfers can have a destination branch."
            })

        return attrs

