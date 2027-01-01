
from django.urls import path

from .views import (
    ItemCategoryListCreateView,
    ItemCategoryDetailView,
    UnitOfMeasureListCreateView,
    UnitOfMeasureDetailView,
    ItemListCreateView,
    ItemCodeReservationView,
    ItemDetailView,
    StockTransactionView,
    StockBalanceListView,
    StockMovementListView,
)

urlpatterns = [
    path(
        "business/<uuid:business_id>/categories/",
        ItemCategoryListCreateView.as_view(),
        name="item-category-list",
    ),
    path(
        "business/<uuid:business_id>/categories/<uuid:pk>/",
        ItemCategoryDetailView.as_view(),
        name="item-category-detail",
    ),
    path(
        "business/<uuid:business_id>/units/",
        UnitOfMeasureListCreateView.as_view(),
        name="unit-list",
    ),
    path(
        "business/<uuid:business_id>/units/<uuid:pk>/",
        UnitOfMeasureDetailView.as_view(),
        name="unit-detail",
    ),
    path(
        "business/<uuid:business_id>/items/",
        ItemListCreateView.as_view(),
        name="item-list",
    ),
    path(
        "business/<uuid:business_id>/items/reserve-code/",
        ItemCodeReservationView.as_view(),
        name="item-code-reservation",
    ),
    path(
        "business/<uuid:business_id>/items/<uuid:pk>/",
        ItemDetailView.as_view(),
        name="item-detail",
    ),
       path(
        "business/<uuid:business_id>/stock/transactions/",
        StockTransactionView.as_view(),
        name="stock-transaction",
    ),
        path(
        "business/<uuid:business_id>/stock/balances/",
        StockBalanceListView.as_view(),
        name="stock-balance-list",
    ),
    path(
        "business/<uuid:business_id>/stock/movements/",
        StockMovementListView.as_view(),
        name="stock-movement-list",
    ),
]
