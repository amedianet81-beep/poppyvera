
from rest_framework import generics, permissions
from rest_framework.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from apps.businesses.models import Business, BusinessMembership
from .serializers import (
    BusinessProfileSerializer,
    BusinessRegistrationSerializer,
)


class BusinessRegistrationView(generics.CreateAPIView):
    queryset = Business.objects.all()
    serializer_class = BusinessRegistrationSerializer
    permission_classes = [permissions.IsAuthenticated]


class BusinessListView(generics.ListAPIView):
    serializer_class = BusinessRegistrationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Business.objects.filter(
            memberships__user=self.request.user,
            memberships__status=BusinessMembership.Status.ACTIVE
        ).distinct()


class BusinessDetailView(generics.RetrieveUpdateAPIView):
    serializer_class = BusinessProfileSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Business.objects.filter(
            memberships__user=self.request.user,
            memberships__status=BusinessMembership.Status.ACTIVE
        ).distinct()

    def get_object(self):
        business = super().get_object()
        membership = BusinessMembership.objects.filter(
            business=business,
            user=self.request.user,
            status=BusinessMembership.Status.ACTIVE,
        ).only("role").first()

        if (
            self.request.method in {"PUT", "PATCH"}
            and (
                membership is None
                or membership.role
                not in {
                    BusinessMembership.Role.OWNER,
                    BusinessMembership.Role.ADMIN,
                }
            )
        ):
            raise PermissionDenied(
                "Only active business owners and admins can update the profile."
            )

        return business

from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework import generics, permissions
from rest_framework.exceptions import PermissionDenied

from apps.businesses.models import Business, BusinessMembership
from .serializers import EmployeeSerializer

User = get_user_model()


class EmployeeListView(generics.ListAPIView):
    serializer_class = EmployeeSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_business(self):
        business = get_object_or_404(
            Business,
            pk=self.kwargs["business_id"],
            memberships__user=self.request.user,
            memberships__status=BusinessMembership.Status.ACTIVE
        )
        return business

    def get_queryset(self):
        business = self.get_business()

        return BusinessMembership.objects.filter(
            business=business
        ).select_related("user").order_by("created_at")


class EmployeeCreateView(generics.CreateAPIView):
    serializer_class = EmployeeSerializer
    permission_classes = [permissions.IsAuthenticated]

    def create(self, request, *args, **kwargs):
        raise PermissionDenied(
            "Employee invitation must be completed through the invitation workflow."
        )
