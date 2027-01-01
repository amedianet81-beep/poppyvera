from apps.businesses.models import BusinessMembership
from apps.branches.models import Branch


BUSINESS_WIDE_BRANCH_ROLES = {
    BusinessMembership.Role.OWNER,
    BusinessMembership.Role.ADMIN,
}


def permitted_active_branches(business, membership):
    queryset = Branch.objects.filter(
        business=business,
        is_active=True,
    )

    if membership.role in BUSINESS_WIDE_BRANCH_ROLES:
        return queryset

    return queryset.filter(
        staff_memberships__membership=membership,
        staff_memberships__is_active=True,
    ).distinct()
