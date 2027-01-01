from rest_framework.permissions import BasePermission

from apps.businesses.models import BusinessMembership


AUTHORIZED_PROOF_ROLES = {
    BusinessMembership.Role.OWNER,
    BusinessMembership.Role.ADMIN,
    BusinessMembership.Role.ACCOUNTANT,
}


def can_access_payment_proof(user, payment):
    if not user or not user.is_authenticated:
        return False
    return BusinessMembership.objects.filter(
        user=user,
        business_id=payment.order.business_id,
        status=BusinessMembership.Status.ACTIVE,
        role__in=AUTHORIZED_PROOF_ROLES,
    ).exists()


class CanAccessGuestPaymentProof(BasePermission):
    def has_object_permission(self, request, view, obj):
        return can_access_payment_proof(request.user, obj)
