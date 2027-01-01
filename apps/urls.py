
from django.urls import path
from .views import BusinessRegistrationView

urlpatterns = [
    path(
        "register/",
        BusinessRegistrationView.as_view(),
        name="business-register"
    ),
]
