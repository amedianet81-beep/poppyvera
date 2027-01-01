
from django.contrib import admin
from django.conf import settings
from django.conf.urls.static import static
from django.urls import path, include
from apps.guest_orders.views import PublicGuestOrderCreateView, PublicGuestOrderTrackingView
from config.views import health_check

urlpatterns = [
    path("health/", health_check, name="health-check"),
    path("admin/", admin.site.urls),
    path("api/auth/", include("apps.accounts.api.urls")),
     # Business API
    path("api/businesses/", include("apps.businesses.api.urls")),
    path("api/branches/", include("apps.branches.api.urls")),
    path("api/inventory/", include("apps.inventory.api.urls")),
    path("api/customers/", include("apps.customers.api.urls")),
    path("api/sales/", include("apps.sales.api.urls")),
    path("api/guest-orders/", include("apps.guest_orders.urls")),
    path("api/public/", include("apps.businesses.api.public_urls")),
    path("api/public/storefronts/<slug:slug>/orders/", PublicGuestOrderCreateView.as_view()),
    path("api/public/orders/track/", PublicGuestOrderTrackingView.as_view()),
]

if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT,
    )
