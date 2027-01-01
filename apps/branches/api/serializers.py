
from rest_framework import serializers

from apps.branches.models import Branch


class BranchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Branch
        fields = [
            "id",
            "business",
            "branch_code",
            "name",
            "phone",
            "email",
            "address",
            "is_head_office",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "business",
            "is_head_office",
            "created_at",
            "updated_at",
        ]

    def validate_branch_code(self, value):
        value = value.strip().upper()

        if not value:
            raise serializers.ValidationError(
                "Branch code is required."
            )

        return value

    def validate_name(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Branch name is required."
            )

        return value

from apps.branches.models import BranchMembership
from apps.businesses.models import BusinessMembership


class BranchMembershipSerializer(serializers.ModelSerializer):
    class Meta:
        model = BranchMembership
        fields = [
            "id",
            "membership",
            "branch",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["id", "created_at"]

    def validate(self, attrs):
        membership = attrs.get(
            "membership",
            getattr(self.instance, "membership", None)
        )
        branch = attrs.get(
            "branch",
            getattr(self.instance, "branch", None)
        )

        if membership and branch:
            if membership.business_id != branch.business_id:
                raise serializers.ValidationError(
                    "Membership and branch must belong to the same business."
                )

        return attrs

from django.contrib.auth import get_user_model
from rest_framework import serializers

from apps.businesses.models import BusinessMembership

User = get_user_model()


class EmployeeSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    phone_number = serializers.CharField(
        source="user.phone_number",
        read_only=True
    )
    first_name = serializers.CharField(
        source="user.first_name",
        read_only=True
    )
    last_name = serializers.CharField(
        source="user.last_name",
        read_only=True
    )

    class Meta:
        model = BusinessMembership
        fields = [
            "id",
            "user",
            "email",
            "phone_number",
            "first_name",
            "last_name",
            "role",
            "status",
            "invited_at",
            "joined_at",
            "created_at",
        ]
        read_only_fields = fields
