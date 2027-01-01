from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, permissions, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.businesses.models import Business, BusinessMembership
from apps.branches.permissions import permitted_active_branches
from apps.customers.models import Customer

from ..models import Sale, CustomerPaymentReceipt
from ..serializers import (
    CustomerCreditDetailSerializer,
    CustomerOutstandingSerializer,
    CustomerPaymentReceiptCreateSerializer,
    CustomerPaymentReceiptSerializer,
    SaleCreateSerializer,
    SaleSerializer,
)

BUSINESS_TIMEZONE = ZoneInfo("Asia/Colombo")


SALES_WRITE_ROLES = {
    BusinessMembership.Role.OWNER,
    BusinessMembership.Role.ADMIN,
    BusinessMembership.Role.MANAGER,
    BusinessMembership.Role.SALES_MANAGER,
    BusinessMembership.Role.SALES_REP,
    BusinessMembership.Role.CASHIER,
}


class SalesBusinessAccessMixin:
    permission_classes = [permissions.IsAuthenticated]

    def get_business(self):
        return get_object_or_404(
            Business,
            pk=self.kwargs["business_id"],
            memberships__user=self.request.user,
            memberships__status=BusinessMembership.Status.ACTIVE,
        )

    def get_membership(self):
        return get_object_or_404(
            BusinessMembership,
            business=self.get_business(),
            user=self.request.user,
            status=BusinessMembership.Status.ACTIVE,
        )

    def get_permitted_branches(self):
        return permitted_active_branches(
            self.get_business(),
            self.get_membership(),
        )

    def check_branch_access(self, branch):
        if not self.get_permitted_branches().filter(pk=branch.pk).exists():
            raise PermissionDenied(
                "You do not have permission to access this branch."
            )

    def check_write_permission(self):
        membership = self.get_membership()
        if membership.role not in SALES_WRITE_ROLES:
            raise PermissionDenied(
                "You do not have permission to manage sales."
            )
        return membership


class SaleListCreateView(SalesBusinessAccessMixin, generics.ListCreateAPIView):
    serializer_class = SaleSerializer

    def get_queryset(self):
        queryset = Sale.objects.filter(
            business=self.get_business(),
            branch__in=self.get_permitted_branches(),
        ).select_related(
            "business",
            "branch",
            "customer",
            "created_by",
        ).prefetch_related("items", "payments")

        invoice_number = self.request.query_params.get("invoice_number")
        if invoice_number:
            queryset = queryset.filter(
                invoice_number__icontains=invoice_number.strip()
            )

        customer_id = self.request.query_params.get("customer")
        if customer_id:
            queryset = queryset.filter(customer_id=customer_id)

        sale_status = self.request.query_params.get("status")
        if sale_status:
            queryset = queryset.filter(status=sale_status)

        date = self.request.query_params.get("date")
        if date:
            queryset = queryset.filter(sale_date__date=date)

        date_from = self.request.query_params.get("date_from")
        if date_from:
            queryset = queryset.filter(sale_date__date__gte=date_from)

        date_to = self.request.query_params.get("date_to")
        if date_to:
            queryset = queryset.filter(sale_date__date__lte=date_to)

        return queryset

    def create(self, request, *args, **kwargs):
        self.check_write_permission()
        serializer = SaleCreateSerializer(
            data=request.data,
            context=self.get_serializer_context(),
        )
        serializer.is_valid(raise_exception=True)
        sale = serializer.save()
        output = SaleSerializer(
            sale,
            context=self.get_serializer_context(),
        )
        return Response(output.data, status=status.HTTP_201_CREATED)


class SalesSummaryView(SalesBusinessAccessMixin, generics.GenericAPIView):
    def get(self, request, *args, **kwargs):
        business = self.get_business()
        date_value = request.query_params.get("date")
        if date_value:
            try:
                business_date = datetime.strptime(
                    date_value,
                    "%Y-%m-%d",
                ).date()
            except ValueError:
                return Response(
                    {"detail": "date must use YYYY-MM-DD format."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            business_date = timezone.localdate(
                timezone.now(),
                timezone=BUSINESS_TIMEZONE,
            )

        start = datetime.combine(
            business_date,
            time.min,
            tzinfo=BUSINESS_TIMEZONE,
        )
        end = start + timedelta(days=1)
        total = (
            Sale.objects.filter(
                business=business,
                branch__in=self.get_permitted_branches(),
                status=Sale.Status.COMPLETED,
                sale_date__gte=start,
                sale_date__lt=end,
            )
            .aggregate(total=Sum("total"))["total"]
            or Decimal("0")
        )

        return Response({
            "date": business_date.isoformat(),
            "currency_code": business.default_currency_code,
            "total": f"{total:.2f}",
        })


class SaleDetailView(SalesBusinessAccessMixin, generics.RetrieveAPIView):
    serializer_class = SaleSerializer
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        return Sale.objects.filter(
            business=self.get_business(),
            branch__in=self.get_permitted_branches(),
        ).select_related(
            "business",
            "branch",
            "customer",
            "created_by",
        ).prefetch_related("items", "payments")


class CreditRecoveryListCreateView(
    SalesBusinessAccessMixin,
    generics.ListCreateAPIView,
):
    serializer_class = CustomerPaymentReceiptSerializer

    def get_queryset(self):
        queryset = CustomerPaymentReceipt.objects.filter(
            business=self.get_business(),
            branch__in=self.get_permitted_branches(),
        ).select_related(
            "business",
            "branch",
            "customer",
            "created_by",
        ).prefetch_related("allocations")

        customer_id = self.request.query_params.get("customer")
        if customer_id:
            queryset = queryset.filter(customer_id=customer_id)

        payment_method = self.request.query_params.get("payment_method")
        if payment_method:
            queryset = queryset.filter(payment_method=payment_method)

        date_from = self.request.query_params.get("date_from")
        if date_from:
            queryset = queryset.filter(received_at__date__gte=date_from)

        date_to = self.request.query_params.get("date_to")
        if date_to:
            queryset = queryset.filter(received_at__date__lte=date_to)

        return queryset

    def create(self, request, *args, **kwargs):
        self.check_write_permission()
        serializer = CustomerPaymentReceiptCreateSerializer(
            data=request.data,
            context=self.get_serializer_context(),
        )
        serializer.is_valid(raise_exception=True)
        receipt = serializer.save()
        output = CustomerPaymentReceiptSerializer(
            receipt,
            context=self.get_serializer_context(),
        )
        response_status = (
            status.HTTP_201_CREATED
            if getattr(serializer, "created", False)
            else status.HTTP_200_OK
        )
        return Response(output.data, status=response_status)


class CreditRecoveryDetailView(
    SalesBusinessAccessMixin,
    generics.RetrieveAPIView,
):
    serializer_class = CustomerPaymentReceiptSerializer
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        return CustomerPaymentReceipt.objects.filter(
            business=self.get_business(),
            branch__in=self.get_permitted_branches(),
        ).select_related(
            "business",
            "branch",
            "customer",
            "created_by",
        ).prefetch_related("allocations")


class CreditCustomerListView(
    SalesBusinessAccessMixin,
    generics.ListAPIView,
):
    serializer_class = CustomerOutstandingSerializer

    def get_queryset(self):
        return Customer.objects.filter(
            business=self.get_business(),
            sales__status=Sale.Status.COMPLETED,
            sales__branch__in=self.get_permitted_branches(),
        ).distinct().order_by("name", "customer_code")

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        customers = []
        for customer in queryset:
            serializer = CustomerOutstandingSerializer(
                customer,
                context=self.get_serializer_context(),
            )
            if serializer.data["outstanding"] > 0:
                customers.append(customer)

        serializer = CustomerOutstandingSerializer(
            customers,
            many=True,
            context=self.get_serializer_context(),
        )
        return Response(serializer.data)


class CreditCustomerDetailView(
    SalesBusinessAccessMixin,
    generics.RetrieveAPIView,
):
    serializer_class = CustomerCreditDetailSerializer

    def get_queryset(self):
        return Customer.objects.filter(
            business=self.get_business(),
        )
