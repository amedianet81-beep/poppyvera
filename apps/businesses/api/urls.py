
from django.urls import path
from .views import EmployeeListView

from .views import (
    BusinessRegistrationView,
    BusinessListView,
    BusinessDetailView,
)
from .storefront_views import StorefrontManagementView

urlpatterns = [
    path("register/", BusinessRegistrationView.as_view(), name="business-register"),
    path("", BusinessListView.as_view(), name="business-list"),
    path(
        "<uuid:business_id>/storefront/",
        StorefrontManagementView.as_view(),
        name="storefront-management",
    ),
    path("<uuid:pk>/", BusinessDetailView.as_view(), name="business-detail"),
    path(    "<uuid:business_id>/employees/",
    EmployeeListView.as_view(),
    name="employee-list",
),
]
