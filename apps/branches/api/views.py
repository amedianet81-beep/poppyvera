
from django.shortcuts import get_object_or_404

from rest_framework import generics, permissions
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from apps.businesses.models import Business, BusinessMembership
from apps.branches.models import Branch
from apps.branches.permissions import permitted_active_branches
from .serializers import BranchSerializer


class BranchAccessMixin:
    permission_classes = [permissions.IsAuthenticated]

    def get_business(self):
        business_id = self.kwargs.get("business_id")

        return get_object_or_404(
            Business,
            pk=business_id,
            memberships__user=self.request.user,
            memberships__status=BusinessMembership.Status.ACTIVE
        )

    def get_membership(self):
        return BusinessMembership.objects.get(
            business=self.get_business(),
            user=self.request.user,
            status=BusinessMembership.Status.ACTIVE,
        )

    def get_permitted_branches(self):
        return permitted_active_branches(
            self.get_business(),
            self.get_membership(),
        )


class BranchListCreateView(BranchAccessMixin, generics.ListCreateAPIView):
    serializer_class = BranchSerializer

    def get_queryset(self):
        return self.get_permitted_branches().order_by(
            "-is_head_office", "name"
        )

    def perform_create(self, serializer):
        business = self.get_business()

        membership = BusinessMembership.objects.get(
            business=business,
            user=self.request.user,
            status=BusinessMembership.Status.ACTIVE
        )

        allowed_roles = [
            BusinessMembership.Role.OWNER,
            BusinessMembership.Role.ADMIN,
            BusinessMembership.Role.MANAGER,
        ]

        if membership.role not in allowed_roles:
            raise PermissionDenied(
                "You do not have permission to create branches."
            )

        serializer.save(business=business)


class BranchDetailView(BranchAccessMixin, generics.RetrieveUpdateAPIView):
    serializer_class = BranchSerializer
    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        return self.get_permitted_branches()

from apps.branches.models import BranchMembership
from .serializers import BranchMembershipSerializer


class BranchMembershipListCreateView(
    BranchAccessMixin,
    generics.ListCreateAPIView
):
    serializer_class = BranchMembershipSerializer

    def get_queryset(self):
        business = self.get_business()

        return BranchMembership.objects.filter(
            branch__business=business
        ).select_related(
            "branch",
            "membership",
            "membership__user"
        )

    def perform_create(self, serializer):
        business = self.get_business()

        membership = BusinessMembership.objects.get(
            business=business,
            user=self.request.user,
            status=BusinessMembership.Status.ACTIVE
        )

        allowed_roles = [
            BusinessMembership.Role.OWNER,
            BusinessMembership.Role.ADMIN,
        ]

        if membership.role not in allowed_roles:
            raise PermissionDenied(
                "Only business owners and admins can assign branch memberships."
            )

        serializer.save()

