from django.urls import path

from .storefront_views import (
    PublicCategoryListView,
    PublicProductDetailView,
    PublicProductListView,
    PublicStorefrontDetailView,
    PublicStorefrontListView,
)


urlpatterns = [
    path(
        "storefronts/",
        PublicStorefrontListView.as_view(),
        name="public-storefront-list",
    ),
    path(
        "storefronts/<slug:slug>/",
        PublicStorefrontDetailView.as_view(),
        name="public-storefront-detail",
    ),
    path(
        "storefronts/<slug:slug>/categories/",
        PublicCategoryListView.as_view(),
        name="public-storefront-categories",
    ),
    path(
        "storefronts/<slug:slug>/products/",
        PublicProductListView.as_view(),
        name="public-storefront-products",
    ),
    path(
        "storefronts/<slug:slug>/products/<uuid:product_id>/",
        PublicProductDetailView.as_view(),
        name="public-storefront-product-detail",
    ),
]
