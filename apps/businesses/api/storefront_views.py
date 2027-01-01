from decimal import Decimal, InvalidOperation
from uuid import UUID

from django.db.models import (
    DecimalField,
    F,
    OuterRef,
    Q,
    Subquery,
    Value,
)
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from rest_framework import generics, permissions, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.businesses.models import (
    Business,
    BusinessMembership,
    Storefront,
)
from apps.inventory.models import Item, ItemCategory, StockBalance

from .storefront_serializers import (
    PublicCategorySerializer,
    PublicProductSerializer,
    PublicStorefrontSerializer,
    StorefrontManagementSerializer,
)


class PublicPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


class PublicReadMixin:
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]


class StorefrontPublicMixin(PublicReadMixin):
    def get_storefront(self):
        return get_object_or_404(
            Storefront.objects.select_related(
                "business",
                "fulfillment_branch",
            ),
            public_slug=self.kwargs["slug"],
            is_enabled=True,
            business__is_active=True,
            fulfillment_branch__is_active=True,
        )

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["storefront"] = self.get_storefront()
        return context


class PublicStorefrontDetailView(
    StorefrontPublicMixin,
    generics.RetrieveAPIView,
):
    serializer_class = PublicStorefrontSerializer
    throttle_scope = "public_storefront"

    def get_object(self):
        return self.get_storefront()


class PublicStorefrontListView(
    PublicReadMixin,
    generics.ListAPIView,
):
    serializer_class = PublicStorefrontSerializer
    pagination_class = PublicPagination
    throttle_scope = "public_storefront_list"

    def get_queryset(self):
        queryset = Storefront.objects.select_related(
            "business",
            "fulfillment_branch",
        ).filter(
            is_enabled=True,
            business__is_active=True,
            fulfillment_branch__is_active=True,
            fulfillment_branch__business=F("business"),
        )

        search = self.request.query_params.get("search", "").strip()
        if len(search) > 100:
            raise ValidationError({
                "search": "Search text must not exceed 100 characters."
            })
        if search:
            queryset = queryset.filter(
                business__name__icontains=search
            )

        return queryset.order_by("business__name", "public_slug")


class PublicCategoryListView(
    StorefrontPublicMixin,
    generics.ListAPIView,
):
    serializer_class = PublicCategorySerializer
    pagination_class = PublicPagination
    throttle_scope = "public_categories"

    def get_queryset(self):
        storefront = self.get_storefront()
        return ItemCategory.objects.filter(
            business=storefront.business,
            is_active=True,
        ).order_by("name")


def public_product_queryset(storefront):
    available_stock = (
        StockBalance.objects.filter(
            item=OuterRef("pk"),
            branch=storefront.fulfillment_branch,
        )
        .annotate(
            available=F("quantity") - F("reserved_quantity"),
        )
        .values("available")[:1]
    )

    return Item.objects.filter(
        business=storefront.business,
        is_active=True,
        category__is_active=True,
    ).select_related(
        "category",
        "unit",
    ).annotate(
        available_quantity=Coalesce(
            Subquery(
                available_stock,
                output_field=DecimalField(
                    max_digits=14,
                    decimal_places=3,
                ),
            ),
            Value(
                Decimal("0"),
                output_field=DecimalField(
                    max_digits=14,
                    decimal_places=3,
                ),
            ),
        ),
    )


class PublicProductListView(
    StorefrontPublicMixin,
    generics.ListAPIView,
):
    serializer_class = PublicProductSerializer
    pagination_class = PublicPagination
    throttle_scope = "public_products"

    def get_queryset(self):
        storefront = self.get_storefront()
        queryset = public_product_queryset(storefront)
        params = self.request.query_params

        search = params.get("search", "").strip()
        if len(search) > 100:
            raise ValidationError({
                "search": "Search text must not exceed 100 characters."
            })
        if search:
            queryset = queryset.filter(
                Q(name__icontains=search)
                | Q(description__icontains=search)
            )

        category = params.get("category")
        if category:
            try:
                category_id = UUID(category)
            except (TypeError, ValueError):
                raise ValidationError({
                    "category": "Category must be a valid identifier."
                })
            queryset = queryset.filter(category_id=category_id)

        in_stock = params.get("in_stock")
        if in_stock:
            normalized = in_stock.lower()
            if normalized not in {"true", "false"}:
                raise ValidationError({
                    "in_stock": "in_stock must be true or false."
                })
            if normalized == "true":
                queryset = queryset.filter(available_quantity__gt=0)
            else:
                queryset = queryset.filter(available_quantity__lte=0)

        min_price = params.get("min_price")
        max_price = params.get("max_price")
        try:
            minimum = Decimal(min_price) if min_price else None
            maximum = Decimal(max_price) if max_price else None
        except (InvalidOperation, TypeError):
            raise ValidationError({
                "price": "Price filters must be valid decimal values."
            })

        if minimum is not None and minimum < 0:
            raise ValidationError({
                "min_price": "Minimum price cannot be negative."
            })
        if maximum is not None and maximum < 0:
            raise ValidationError({
                "max_price": "Maximum price cannot be negative."
            })
        if (
            minimum is not None
            and maximum is not None
            and minimum > maximum
        ):
            raise ValidationError({
                "price": "Minimum price cannot exceed maximum price."
            })
        if minimum is not None:
            queryset = queryset.filter(selling_price__gte=minimum)
        if maximum is not None:
            queryset = queryset.filter(selling_price__lte=maximum)

        return queryset.order_by("name")


class PublicProductDetailView(
    StorefrontPublicMixin,
    generics.RetrieveAPIView,
):
    serializer_class = PublicProductSerializer
    lookup_url_kwarg = "product_id"
    throttle_scope = "public_product_detail"

    def get_queryset(self):
        return public_product_queryset(self.get_storefront())


class StorefrontManagementView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get_business_and_membership(self):
        business = get_object_or_404(
            Business,
            pk=self.kwargs["business_id"],
            is_active=True,
            memberships__user=self.request.user,
            memberships__status=BusinessMembership.Status.ACTIVE,
        )
        membership = get_object_or_404(
            BusinessMembership,
            business=business,
            user=self.request.user,
            status=BusinessMembership.Status.ACTIVE,
        )
        if membership.role not in {
            BusinessMembership.Role.OWNER,
            BusinessMembership.Role.ADMIN,
        }:
            raise PermissionDenied(
                "Only active business owners and admins can manage storefronts."
            )
        return business

    def get(self, request, *args, **kwargs):
        business = self.get_business_and_membership()
        storefront = get_object_or_404(
            Storefront,
            business=business,
        )
        serializer = StorefrontManagementSerializer(
            storefront,
            context={"business": business, "request": request},
        )
        return Response(serializer.data)

    def patch(self, request, *args, **kwargs):
        business = self.get_business_and_membership()
        storefront = Storefront.objects.filter(business=business).first()
        serializer = StorefrontManagementSerializer(
            storefront,
            data=request.data,
            partial=True,
            context={"business": business, "request": request},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(
            serializer.data,
            status=status.HTTP_200_OK,
        )
