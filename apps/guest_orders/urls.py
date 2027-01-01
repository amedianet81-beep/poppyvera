from django.urls import path

from .views import GuestOrderPaymentProofView, GuestOrderPaymentProofUploadView, StaffGuestOrderListView, StaffGuestOrderDetailView, StaffGuestOrderStatusView, StaffGuestPaymentVerifyView


urlpatterns = [
    path("", StaffGuestOrderListView.as_view(), name="guest-order-list"),
    path("<uuid:order_id>/", StaffGuestOrderDetailView.as_view(), name="guest-order-detail"),
    path("<uuid:order_id>/status/", StaffGuestOrderStatusView.as_view(), name="guest-order-status"),
    path("<uuid:order_id>/payments/<uuid:payment_id>/verify/", StaffGuestPaymentVerifyView.as_view(), name="guest-payment-verify"),
    path("<uuid:order_id>/payments/<uuid:payment_id>/proof/upload/", GuestOrderPaymentProofUploadView.as_view(), name="guest-payment-proof-upload"),
    path(
        "payments/<uuid:payment_id>/proof/",
        GuestOrderPaymentProofView.as_view(),
        name="guest-order-payment-proof",
    ),
]
