from django.db import transaction
from rest_framework import serializers

from apps.customers.models import Customer
from apps.customers.services import allocate_customer_code


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = ["id", "business", "customer_code", "name", "customer_type", "phone_number", "alternative_phone_number", "email", "address", "business_registration_number", "credit_limit", "is_active", "notes", "created_at", "updated_at"]
        read_only_fields = ["id", "business", "customer_code", "created_at", "updated_at"]

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Customer name is required.")
        return value

    def validate_credit_limit(self, value):
        if value < 0:
            raise serializers.ValidationError("Credit limit cannot be negative.")
        return value

    def validate(self, attrs):
        if attrs.get("customer_type", getattr(self.instance, "customer_type", None)) == Customer.CustomerType.COMPANY and not attrs.get("business_registration_number", getattr(self.instance, "business_registration_number", "")):
            # Registration is optional for both types in Phase 1; keep this hook for future policy.
            pass
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        validated_data["customer_code"] = allocate_customer_code(validated_data["business"])
        return Customer.objects.create(**validated_data)
