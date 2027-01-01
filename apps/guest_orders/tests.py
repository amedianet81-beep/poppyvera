from datetime import timedelta
from decimal import Decimal
import tempfile
import uuid

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from django.utils import timezone

from apps.accounts.models import User
from apps.businesses.models import BusinessMembership
from apps.branches.models import Branch
from apps.businesses.models import Business, Storefront
from apps.inventory.models import Item, ItemCategory, UnitOfMeasure

from .models import GuestOrder, GuestOrderItem, GuestOrderPayment, StockReservation


class GuestOrderModelTests(TestCase):
    def setUp(self):
        self.business = Business.objects.create(name="Primary")
        self.other_business = Business.objects.create(name="Other")
        self.branch = Branch.objects.create(business=self.business, branch_code="MAIN", name="Main")
        self.other_branch = Branch.objects.create(business=self.other_business, branch_code="MAIN", name="Other")
        self.storefront = Storefront.objects.create(
            business=self.business, public_slug="primary-shop", is_enabled=True, fulfillment_branch=self.branch
        )
        self.other_storefront = Storefront.objects.create(
            business=self.other_business, public_slug="other-shop", is_enabled=True, fulfillment_branch=self.other_branch
        )
        category = ItemCategory.objects.create(business=self.business, name="General")
        unit = UnitOfMeasure.objects.create(business=self.business, name="Each", abbreviation="EA")
        self.item = Item.objects.create(
            business=self.business, item_code="ITEM-000001", name="Widget", category=category, unit=unit,
            selling_price=Decimal("10.00")
        )
        self.other_item = Item.objects.create(
            business=self.other_business, item_code="ITEM-000001", name="Other widget",
            category=ItemCategory.objects.create(business=self.other_business, name="General"),
            unit=UnitOfMeasure.objects.create(business=self.other_business, name="Each", abbreviation="EA"),
            selling_price=Decimal("20.00")
        )

    def make_payment(self, business=None, user=None):
        order = self.order() if business is None else self.order(business=business)
        proof = SimpleUploadedFile("slip.jpg", b"private proof", content_type="image/jpeg")
        payment = GuestOrderPayment.objects.create(
            order=order, payment_method="BANK_TRANSFER", amount=10,
            proof_file=proof, idempotency_key=f"pay-{order.id}", request_hash="c" * 64,
        )
        return payment

    def order(self, **overrides):
        values = dict(
            business=self.business, storefront=self.storefront, fulfillment_branch=self.branch,
            order_number=f"GV-{uuid.uuid4().hex[:8]}", idempotency_key=f"request-{uuid.uuid4().hex}", customer_name="Alice",
            customer_phone="0771234567", customer_phone_hash=GuestOrder.hash_lookup("0771234567"),
            delivery_address="1 Main Street", currency_code="LKR", subtotal=Decimal("10.00"),
            delivery_fee=Decimal("0.00"), total=Decimal("10.00"),
            expires_at=timezone.now() + timedelta(hours=1), tracking_secret_hash="a" * 64,
        )
        values.update(overrides)
        return GuestOrder.objects.create(**values)

    def test_order_defaults_and_required_fields(self):
        order = self.order()
        self.assertEqual(order.order_status, GuestOrder.OrderStatus.PENDING_RESERVATION)
        self.assertEqual(order.payment_status, GuestOrder.PaymentStatus.UNPAID)
        self.assertTrue(order.id)

    def test_unique_order_number_and_idempotency(self):
        order = self.order(order_number="GV-000001", idempotency_key="request-1")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.order(order_number="GV-000002", idempotency_key="request-1")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.order(order_number="GV-000001", idempotency_key="request-3")

    def test_non_negative_totals_are_database_constrained(self):
        with self.assertRaises(IntegrityError):
            self.order(subtotal=Decimal("-1.00"))

    def test_storefront_and_branch_must_match_business_and_storefront(self):
        order = GuestOrder(
            business=self.business, storefront=self.other_storefront, fulfillment_branch=self.branch,
            order_number="GV-000002", idempotency_key="request-2", customer_name="Alice",
            customer_phone="1", customer_phone_hash="a", delivery_address="x", currency_code="LKR",
            subtotal=0, total=0, expires_at=timezone.now(), tracking_secret_hash="a",
        )
        with self.assertRaises(ValidationError):
            order.full_clean()

    def test_item_positive_quantity_and_business_validation(self):
        order = self.order()
        item = GuestOrderItem(order=order, item=self.item, item_name="Widget", item_code="ITEM-000001", quantity=2, unit_price=10, line_total=20)
        item.full_clean()
        item.save()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                GuestOrderItem.objects.create(order=order, item=self.item, item_name="Widget", item_code="ITEM-000001", quantity=0, unit_price=10, line_total=0)
        foreign = GuestOrderItem(order=order, item=self.other_item, item_name="Other", item_code="ITEM-000001", quantity=1, unit_price=20, line_total=20)
        with self.assertRaises(ValidationError):
            foreign.full_clean()

    def test_payment_methods_status_and_upload_does_not_mark_paid(self):
        order = self.order()
        cod = GuestOrderPayment.objects.create(order=order, payment_method="COD", amount=10, idempotency_key="pay-1", request_hash="b" * 64)
        self.assertEqual(cod.payment_status, GuestOrderPayment.PaymentStatus.SUBMITTED)
        proof = SimpleUploadedFile("slip.jpg", b"not-a-real-image", content_type="image/jpeg")
        transfer = GuestOrderPayment.objects.create(order=order, payment_method="BANK_TRANSFER", amount=10, proof_file=proof, idempotency_key="pay-2", request_hash="c" * 64)
        self.assertNotEqual(transfer.payment_status, GuestOrderPayment.PaymentStatus.PAID)
        self.assertIn("guest_payment_proofs", transfer.proof_file.name)

    def test_payment_idempotency_is_unique_per_order(self):
        order = self.order()
        GuestOrderPayment.objects.create(order=order, payment_method="COD", amount=10, idempotency_key="pay-1", request_hash="b" * 64)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                GuestOrderPayment.objects.create(order=order, payment_method="BANK_TRANSFER", amount=10, idempotency_key="pay-1", request_hash="c" * 64)

    def test_reservation_is_traceable_and_validates_business(self):
        order = self.order()
        reservation = StockReservation(order=order, item=self.item, fulfillment_branch=self.branch, quantity=1, expires_at=order.expires_at)
        reservation.full_clean()
        reservation.save()
        self.assertEqual(reservation.status, StockReservation.Status.ACTIVE)
        foreign = StockReservation(order=order, item=self.other_item, fulfillment_branch=self.branch, quantity=1, expires_at=order.expires_at)
        with self.assertRaises(ValidationError):
            foreign.full_clean()

    def test_reservation_quantity_is_positive(self):
        order = self.order()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                StockReservation.objects.create(order=order, item=self.item, fulfillment_branch=self.branch, quantity=0, expires_at=order.expires_at)


@override_settings(PRIVATE_MEDIA_ROOT=tempfile.gettempdir() + "/popyvera-private-proof-tests")
class GuestPaymentProofAccessTests(GuestOrderModelTests):
    def setUp(self):
        super().setUp()
        self.owner = User.objects.create_user(email="owner@example.com", password="Password123!")
        self.manager = User.objects.create_user(email="manager@example.com", password="Password123!")
        self.foreign_owner = User.objects.create_user(email="foreign@example.com", password="Password123!")
        BusinessMembership.objects.create(business=self.business, user=self.owner, role="owner", status="active")
        BusinessMembership.objects.create(business=self.business, user=self.manager, role="manager", status="active")
        BusinessMembership.objects.create(business=self.other_business, user=self.foreign_owner, role="owner", status="active")
        self.payment = self.make_payment()
        self.client = APIClient()
        self.url = f"/api/guest-orders/payments/{self.payment.id}/proof/"

    def test_proof_has_no_public_url_and_public_media_route_cannot_serve_it(self):
        with self.assertRaises(ValueError):
            _ = self.payment.proof_file.url
        response = self.client.get(f"/media/{self.payment.proof_file.name}")
        self.assertNotEqual(response.status_code, 200)

    def test_unauthenticated_and_unauthorized_users_cannot_access(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.client.force_authenticate(self.manager)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_other_business_user_cannot_access(self):
        self.client.force_authenticate(self.foreign_owner)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_authorized_business_staff_can_access(self):
        self.client.force_authenticate(self.owner)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="payment-proof"')

    def test_missing_proof_returns_not_found_without_internal_details(self):
        self.payment.proof_file.storage.delete(self.payment.proof_file.name)
        self.client.force_authenticate(self.owner)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("private_media", response.content.decode().lower())

    def test_upload_does_not_mark_payment_paid(self):
        self.assertEqual(self.payment.payment_status, GuestOrderPayment.PaymentStatus.SUBMITTED)

    def test_bank_slip_upload_accepts_private_jpeg_without_marking_paid(self):
        self.client.force_authenticate(self.owner)
        upload = SimpleUploadedFile("slip.jpg", b"\xff\xd8\xff\xe0" + b"proof", content_type="image/jpeg")
        response = self.client.post(
            f"/api/guest-orders/{self.payment.order_id}/payments/{self.payment.id}/proof/upload/",
            {"proof_file": upload}, format="multipart",
        )
        self.assertEqual(response.status_code, 200, getattr(response, "data", None))
        self.payment.refresh_from_db()
        self.assertEqual(self.payment.payment_status, GuestOrderPayment.PaymentStatus.UNDER_REVIEW)
        self.assertNotEqual(self.payment.payment_status, GuestOrderPayment.PaymentStatus.PAID)
        with self.assertRaises(ValueError):
            _ = self.payment.proof_file.url

    def test_bank_slip_upload_rejects_invalid_content_and_oversized_file(self):
        self.client.force_authenticate(self.owner)
        bad = SimpleUploadedFile("slip.jpg", b"not-a-jpeg", content_type="image/jpeg")
        response = self.client.post(f"/api/guest-orders/{self.payment.order_id}/payments/{self.payment.id}/proof/upload/", {"proof_file": bad}, format="multipart")
        self.assertEqual(response.status_code, 400)
        oversized = SimpleUploadedFile("slip.pdf", b"%PDF-" + b"x" * (5 * 1024 * 1024), content_type="application/pdf")
        response = self.client.post(f"/api/guest-orders/{self.payment.order_id}/payments/{self.payment.id}/proof/upload/", {"proof_file": oversized}, format="multipart")
        self.assertEqual(response.status_code, 400)

    def test_bank_slip_upload_is_business_isolated(self):
        self.client.force_authenticate(self.foreign_owner)
        upload = SimpleUploadedFile("slip.jpg", b"\xff\xd8\xff", content_type="image/jpeg")
        response = self.client.post(f"/api/guest-orders/{self.payment.order_id}/payments/{self.payment.id}/proof/upload/", {"proof_file": upload}, format="multipart")
        self.assertEqual(response.status_code, 404)
