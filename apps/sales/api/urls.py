from django.urls import path

from .views import (
    CreditCustomerDetailView,
    CreditCustomerListView,
    CreditRecoveryDetailView,
    CreditRecoveryListCreateView,
    SaleDetailView,
    SaleListCreateView,
    SalesSummaryView,
)


urlpatterns = [
    path(
        "business/<uuid:business_id>/sales/",
        SaleListCreateView.as_view(),
        name="sale-list",
    ),
    path(
        "business/<uuid:business_id>/sales/summary/",
        SalesSummaryView.as_view(),
        name="sale-summary",
    ),
    path(
        "business/<uuid:business_id>/sales/<uuid:pk>/",
        SaleDetailView.as_view(),
        name="sale-detail",
    ),
    path(
        "business/<uuid:business_id>/credit-recovery/",
        CreditRecoveryListCreateView.as_view(),
        name="credit-recovery-list",
    ),
    path(
        "business/<uuid:business_id>/credit-recovery/<uuid:pk>/",
        CreditRecoveryDetailView.as_view(),
        name="credit-recovery-detail",
    ),
    path(
        "business/<uuid:business_id>/credit-customers/",
        CreditCustomerListView.as_view(),
        name="credit-customer-list",
    ),
    path(
        "business/<uuid:business_id>/credit-customers/<uuid:pk>/",
        CreditCustomerDetailView.as_view(),
        name="credit-customer-detail",
    ),
]
