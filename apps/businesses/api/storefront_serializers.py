import re
from decimal import Decimal

from rest_framework import serializers

from apps.branches.models import Branch
from apps.businesses.models import Storefront


PUBLIC_SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class StorefrontManagementSerializer(serializers.ModelSerializer):
    fulfillment_branch = serializers.PrimaryKeyRelatedField(
        queryset=Branch.objects.all(),
    )

    class Meta:
        model = Storefront
        fields = [
            "public_slug",
            "is_enabled",
            "fulfillment_branch",
            "public_description",
            "public_address",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["created_at", "updated_at"]

    def validate_public_slug(self, value):
        value = value.strip().lower()
        if not PUBLIC_SLUG_PATTERN.fullmatch(value):
            raise serializers.ValidationError(
                "Public slug must contain lowercase letters, numbers and hyphens."
            )
        return value

    def validate_fulfillment_branch(self, value):
        business = self.context["business"]
        if value.business_id != business.id:
            raise serializers.ValidationError(
                "Fulfillment branch must belong to the same business."
            )
        if not value.is_active:
            raise serializers.ValidationError(
                "Fulfillment branch must be active."
            )
        return value

    def validate(self, attrs):
        branch = attrs.get(
            "fulfillment_branch",
            getattr(self.instance, "fulfillment_branch", None),
        )
        enabled = attrs.get(
            "is_enabled",
            getattr(self.instance, "is_enabled", False),
        )
        if enabled and branch is None:
            raise serializers.ValidationError({
                "fulfillment_branch": (
                    "An active fulfillment branch is required "
                    "for an enabled storefront."
                )
            })
        return attrs

    def create(self, validated_data):
        return Storefront.objects.create(
            business=self.context["business"],
            **validated_data,
        )


class PublicStorefrontSerializer(serializers.ModelSerializer):
    business_name = serializers.CharField(
        source="business.name",
        read_only=True,
    )
    business_logo = serializers.ImageField(
        source="business.logo",
        read_only=True,
        allow_null=True,
    )
    currency_code = serializers.CharField(
        source="business.default_currency_code",
        read_only=True,
    )

    class Meta:
        model = Storefront
        fields = [
            "public_slug",
            "business_name",
            "business_logo",
            "currency_code",
            "public_description",
            "public_address",
        ]


class PublicCategorySerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    name = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)


class PublicProductSerializer(serializers.Serializer):
    id = serializers.UUIDField(read_only=True)
    name = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    category_id = serializers.UUIDField(
        source="category.id",
        read_only=True,
    )
    category_name = serializers.CharField(
        source="category.name",
        read_only=True,
    )
    unit_abbreviation = serializers.CharField(
        source="unit.abbreviation",
        read_only=True,
    )
    selling_price = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        read_only=True,
    )
    currency_code = serializers.SerializerMethodField()
    main_image = serializers.ImageField(read_only=True, allow_null=True)
    additional_image = serializers.ImageField(
        read_only=True,
        allow_null=True,
    )
    available_quantity = serializers.DecimalField(
        max_digits=14,
        decimal_places=3,
        read_only=True,
    )
    availability_status = serializers.SerializerMethodField()

    def get_currency_code(self, _obj):
        return self.context["storefront"].business.default_currency_code

    def get_availability_status(self, obj):
        return (
            "in_stock"
            if obj.available_quantity > Decimal("0")
            else "out_of_stock"
        )
