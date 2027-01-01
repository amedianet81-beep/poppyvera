
from django.urls import path

from .views import (
    BranchListCreateView,
    BranchDetailView,
    BranchMembershipListCreateView,
)

urlpatterns = [
    path(
        "business/<uuid:business_id>/",
        BranchListCreateView.as_view(),
        name="branch-list-create",
    ),
    path(
        "business/<uuid:business_id>/<uuid:pk>/",
        BranchDetailView.as_view(),
        name="branch-detail",
    ),
    path(
        "business/<uuid:business_id>/memberships/",
        BranchMembershipListCreateView.as_view(),
        name="branch-membership-list-create",
    ),
]
