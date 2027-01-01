from django.urls import path

from .views import CustomerDetailView, CustomerListCreateView

urlpatterns = [
    path("business/<uuid:business_id>/customers/", CustomerListCreateView.as_view(), name="customer-list"),
    path("business/<uuid:business_id>/customers/<uuid:pk>/", CustomerDetailView.as_view(), name="customer-detail"),
]
