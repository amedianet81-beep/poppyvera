from django.shortcuts import get_object_or_404
from rest_framework import generics, permissions
from rest_framework.exceptions import PermissionDenied

from apps.businesses.models import Business, BusinessMembership
from apps.customers.models import Customer

from .serializers import CustomerSerializer


class CustomerBusinessAccessMixin:
    permission_classes = [permissions.IsAuthenticated]

    def get_business(self):
        return get_object_or_404(Business, pk=self.kwargs["business_id"], memberships__user=self.request.user, memberships__status=BusinessMembership.Status.ACTIVE)

    def get_membership(self):
        return get_object_or_404(BusinessMembership, business=self.get_business(), user=self.request.user, status=BusinessMembership.Status.ACTIVE)

    def check_write_permission(self):
        membership = self.get_membership()
        if membership.role not in {BusinessMembership.Role.OWNER, BusinessMembership.Role.ADMIN, BusinessMembership.Role.MANAGER}:
            raise PermissionDenied("You do not have permission to manage customers.")


class CustomerListCreateView(CustomerBusinessAccessMixin, generics.ListCreateAPIView):
    serializer_class = CustomerSerializer

    def get_queryset(self):
        queryset = Customer.objects.filter(business=self.get_business())
        search = self.request.query_params.get("search", "").strip()
        if search:
            from django.db.models import Q
            queryset = queryset.filter(Q(name__icontains=search) | Q(customer_code__icontains=search) | Q(phone_number__icontains=search) | Q(email__icontains=search))
        is_active = self.request.query_params.get("is_active")
        if is_active in {"true", "false"}:
            queryset = queryset.filter(is_active=is_active == "true")
        return queryset

    def perform_create(self, serializer):
        self.check_write_permission()
        serializer.save(business=self.get_business())


class CustomerDetailView(CustomerBusinessAccessMixin, generics.RetrieveUpdateAPIView):
    serializer_class = CustomerSerializer
    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        return Customer.objects.filter(business=self.get_business())

    def perform_update(self, serializer):
        self.check_write_permission()
        serializer.save()
