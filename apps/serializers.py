
from django.db import transaction
from rest_framework import serializers

from apps.businesses.models import Business, BusinessMembership
from apps.branches.models import Branch
from apps.currencies.models import Currency, BusinessCurrency


class BusinessRegistrationSerializer(serializers.ModelSerializer):
    first_branch_name = serializers.CharField(
        max_length=200,
        write_only=True
    )
    first_branch_code = serializers.CharField(
        max_length=30,
        write_only=True,
        default="HQ"
    )

    class Meta:
        model = Business
        fields = [
            "id",
            "name",
            "legal_name",
            "business_type",
            "registration_number",
            "email",
            "phone",
            "website",
            "address",
            "country_code",
            "timezone",
            "default_currency_code",
            "first_branch_name",
            "first_branch_code",
        ]
        read_only_fields = ["id"]

    def validate_default_currency_code(self, value):
        value = value.strip().upper()

        if not Currency.objects.filter(
            code=value,
            is_active=True
        ).exists():
            raise serializers.ValidationError(
                "Selected currency does not exist or is inactive."
            )

        return value

    def validate_first_branch_code(self, value):
        value = value.strip().upper()

        if not value:
            raise serializers.ValidationError(
                "Branch code is required."
            )

        return value

    def validate_first_branch_name(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Branch name is required."
            )

        return value

    def validate(self, attrs):
        user = self.context["request"].user

        if BusinessMembership.objects.filter(
            business__name__iexact=attrs["name"].strip(),
            user=user
        ).exists():
            raise serializers.ValidationError({
                "name": "You already have access to a business with this name."
            })

        return attrs

    @transaction.atomic
    def create(self, validated_data):
        user = self.context["request"].user

        branch_name = validated_data.pop("first_branch_name")
        branch_code = validated_data.pop("first_branch_code")

        currency_code = validated_data["default_currency_code"]
        currency = Currency.objects.get(
            code=currency_code,
            is_active=True
        )

        validated_data["name"] = validated_data["name"].strip()

        business = Business.objects.create(**validated_data)

        BusinessMembership.objects.create(
            business=business,
            user=user,
            role=BusinessMembership.Role.OWNER,
            status=BusinessMembership.Status.ACTIVE
        )

        BusinessCurrency.objects.create(
            business=business,
            currency=currency,
            is_default=True,
            is_active=True
        )

        Branch.objects.create(
            business=business,
            branch_code=branch_code,
            name=branch_name,
            is_head_office=True
        )

        return business
