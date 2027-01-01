import hashlib
import secrets
import uuid
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from apps.inventory.models import StockBalance
from apps.businesses.models import BusinessMembership
from .models import GuestOrder, GuestOrderItem, GuestOrderPayment, StockReservation

def create_guest_order(*, storefront, payload, idempotency_key):
    if not idempotency_key or len(idempotency_key) > 100:
        raise ValidationError({"idempotency_key": "A valid idempotency key is required."})
    existing = GuestOrder.objects.filter(business=storefront.business, idempotency_key=idempotency_key).first()
    if existing:
        return existing, None, True
    lines = payload.get("items")
    if not isinstance(lines, list) or not lines:
        raise ValidationError({"items": "At least one item is required."})
    with transaction.atomic():
        phone = str(payload.get("customer_phone", "")).strip()
        order = GuestOrder.objects.create(business=storefront.business, storefront=storefront, fulfillment_branch=storefront.fulfillment_branch,
            order_number=f"PV-{timezone.now():%Y%m%d}-{uuid.uuid4().hex[:10].upper()}", idempotency_key=idempotency_key,
            customer_name=str(payload.get("customer_name", "")).strip(), customer_phone=phone, customer_phone_hash=GuestOrder.hash_lookup(phone),
            delivery_address=str(payload.get("delivery_address", "")).strip(), order_note=str(payload.get("order_note", "")).strip(),
            currency_code=storefront.business.default_currency_code, subtotal=0, delivery_fee=0, total=0,
            expires_at=timezone.now() + timedelta(hours=2), tracking_secret_hash="pending")
        if not order.customer_name or not order.customer_phone or not order.delivery_address:
            raise ValidationError("Customer name, mobile number and delivery address are required.")
        subtotal = Decimal("0.00")
        for line in lines:
            try: quantity = Decimal(str(line.get("quantity")))
            except Exception: raise ValidationError({"items": "Quantities must be valid numbers."})
            if quantity <= 0: raise ValidationError({"items": "Quantities must be greater than zero."})
            item = storefront.business.items.filter(pk=line.get("item_id"), is_active=True, category__is_active=True).first()
            if not item: raise ValidationError({"items": "One or more products are unavailable."})
            balance = StockBalance.objects.select_for_update().filter(item=item, branch=storefront.fulfillment_branch).first()
            if not balance or balance.available_quantity < quantity: raise ValidationError({"items": f"Insufficient available stock for {item.name}."})
            price = item.selling_price
            line_total = (price * quantity).quantize(Decimal("0.01"))
            GuestOrderItem.objects.create(order=order, item=item, item_name=item.name, item_code=item.item_code, quantity=quantity, unit_price=price, line_total=line_total)
            StockReservation.objects.create(order=order, item=item, fulfillment_branch=storefront.fulfillment_branch, quantity=quantity, expires_at=order.expires_at)
            balance.reserved_quantity += quantity; balance.save(update_fields=["reserved_quantity", "updated_at"])
            subtotal += line_total
        method = payload.get("payment_method")
        if method not in GuestOrderPayment.PaymentMethod.values: raise ValidationError({"payment_method": "Unsupported payment method."})
        order.subtotal = subtotal; order.total = subtotal; order.order_status = GuestOrder.OrderStatus.RESERVED
        order.save(update_fields=["subtotal", "total", "order_status", "updated_at"])
        GuestOrderPayment.objects.create(order=order, payment_method=method, amount=order.total, idempotency_key=f"checkout-{idempotency_key}", request_hash=hashlib.sha256(idempotency_key.encode()).hexdigest())
        token = secrets.token_urlsafe(32); order.tracking_secret_hash = GuestOrder.hash_lookup(token); order.save(update_fields=["tracking_secret_hash", "updated_at"])
    return order, token, False

@transaction.atomic
def release_reservations(order):
    for reservation in order.reservations.select_for_update().filter(status=StockReservation.Status.ACTIVE):
        balance = StockBalance.objects.select_for_update().get(item=reservation.item, branch=reservation.fulfillment_branch)
        balance.reserved_quantity = max(Decimal("0"), balance.reserved_quantity - reservation.quantity); balance.save(update_fields=["reserved_quantity", "updated_at"])
        reservation.status = StockReservation.Status.RELEASED; reservation.released_at = timezone.now(); reservation.save(update_fields=["status", "released_at", "updated_at"])

STATUS_ROLES = {BusinessMembership.Role.OWNER, BusinessMembership.Role.ADMIN, BusinessMembership.Role.MANAGER}
TRANSITIONS = {
    GuestOrder.OrderStatus.RESERVED: {GuestOrder.OrderStatus.CONFIRMED, GuestOrder.OrderStatus.CANCELLED},
    GuestOrder.OrderStatus.CONFIRMED: {GuestOrder.OrderStatus.PROCESSING, GuestOrder.OrderStatus.CANCELLED},
    GuestOrder.OrderStatus.PROCESSING: {GuestOrder.OrderStatus.OUT_FOR_DELIVERY, GuestOrder.OrderStatus.CANCELLED},
    GuestOrder.OrderStatus.OUT_FOR_DELIVERY: {GuestOrder.OrderStatus.DELIVERED},
}

@transaction.atomic
def transition_order(*, order_id, user, new_status):
    membership = BusinessMembership.objects.filter(user=user, business_id=GuestOrder.objects.get(pk=order_id).business_id,
        status=BusinessMembership.Status.ACTIVE).first()
    if not membership or membership.role not in STATUS_ROLES:
        raise ValidationError("You do not have permission to change this order.")
    order = GuestOrder.objects.select_for_update().get(pk=order_id)
    if new_status not in GuestOrder.OrderStatus.values or new_status not in TRANSITIONS.get(order.order_status, set()):
        raise ValidationError({"status": "Invalid order status transition."})
    order.order_status = new_status
    if new_status == GuestOrder.OrderStatus.CANCELLED:
        order.cancelled_at = timezone.now()
        order.save(update_fields=["order_status", "cancelled_at", "updated_at"])
        release_reservations(order)
    else:
        order.save(update_fields=["order_status", "updated_at"])
    return order

@transaction.atomic
def verify_payment(*, payment_id, user):
    payment = GuestOrderPayment.objects.select_for_update().select_related("order").get(pk=payment_id)
    allowed = {BusinessMembership.Role.OWNER, BusinessMembership.Role.ADMIN, BusinessMembership.Role.ACCOUNTANT}
    if not BusinessMembership.objects.filter(user=user, business_id=payment.order.business_id,
        status=BusinessMembership.Status.ACTIVE, role__in=allowed).exists():
        raise ValidationError("You do not have permission to verify payments.")
    payment.payment_status = GuestOrderPayment.PaymentStatus.PAID
    payment.verified_at = timezone.now(); payment.verified_by = user
    payment.save(update_fields=["payment_status", "verified_at", "verified_by", "updated_at"])
    payment.order.payment_status = GuestOrder.PaymentStatus.PAID
    payment.order.save(update_fields=["payment_status", "updated_at"])
    return payment
