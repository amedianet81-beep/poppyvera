import io
import tempfile
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.test import APIClient

from apps.branches.models import Branch
from apps.businesses.models import (
    Business,
    BusinessMembership,
    Storefront,
)
from apps.currencies.models import Currency
from apps.inventory.models import (
    Item,
    ItemCategory,
    StockBalance,
    UnitOfMeasure,
)


User = get_user_model()


def uploaded_image(name="logo.jpg", image_format="JPEG", size=(20, 20)):
    stream = io.BytesIO()
    Image.new("RGB", size, "blue").save(stream, format=image_format)
    content_type = {
        "JPEG": "image/jpeg",
        "PNG": "image/png",
        "WEBP": "image/webp",
    }[image_format]
    return SimpleUploadedFile(
        name,
        stream.getvalue(),
        content_type=content_type,
    )


class BusinessProfileApiTests(TestCase):
    def setUp(self):
        self.media_directory = tempfile.TemporaryDirectory()
        self.settings_override = override_settings(
            MEDIA_ROOT=self.media_directory.name
        )
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.addCleanup(self.media_directory.cleanup)

        self.client = APIClient()
        self.owner = User.objects.create_user(
            email="owner@example.com",
            password="test-password",
        )
        self.admin = User.objects.create_user(
            email="admin@example.com",
            password="test-password",
        )
        self.cashier = User.objects.create_user(
            email="cashier@example.com",
            password="test-password",
        )
        self.viewer = User.objects.create_user(
            email="viewer@example.com",
            password="test-password",
        )
        self.other_owner = User.objects.create_user(
            email="other-owner@example.com",
            password="test-password",
        )

        self.business = Business.objects.create(name="Main Shop")
        self.other_business = Business.objects.create(name="Other Shop")
        self._membership(self.owner, self.business, "owner")
        self._membership(self.admin, self.business, "admin")
        self._membership(self.cashier, self.business, "cashier")
        self._membership(self.viewer, self.business, "viewer")
        self._membership(self.other_owner, self.other_business, "owner")

    def _membership(self, user, business, role):
        return BusinessMembership.objects.create(
            business=business,
            user=user,
            role=role,
            status=BusinessMembership.Status.ACTIVE,
        )

    def _detail_url(self, business=None):
        business = business or self.business
        return f"/api/businesses/{business.pk}/"

    def test_owner_can_update_own_business_profile(self):
        self.client.force_authenticate(self.owner)

        response = self.client.patch(
            self._detail_url(),
            {
                "name": "Updated Shop",
                "legal_name": "Updated Shop Ltd",
                "registration_number": "REG-001",
                "address": "Colombo",
                "phone": "+94110000000",
                "email": "shop@example.com",
                "website": "https://example.com",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.business.refresh_from_db()
        self.assertEqual(self.business.name, "Updated Shop")
        self.assertEqual(self.business.registration_number, "REG-001")
        self.assertEqual(self.business.email, "shop@example.com")

    def test_admin_can_update_own_business_profile(self):
        self.client.force_authenticate(self.admin)

        response = self.client.patch(
            self._detail_url(),
            {"name": "Admin Updated"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.business.refresh_from_db()
        self.assertEqual(self.business.name, "Admin Updated")

    def test_cashier_and_viewer_cannot_update_profile(self):
        for user in (self.cashier, self.viewer):
            with self.subTest(user=user.email):
                self.client.force_authenticate(user)
                response = self.client.patch(
                    self._detail_url(),
                    {"name": "Forbidden"},
                    format="json",
                )
                self.assertEqual(response.status_code, 403)

    def test_cross_business_access_is_rejected(self):
        self.client.force_authenticate(self.owner)

        get_response = self.client.get(self._detail_url(self.other_business))
        patch_response = self.client.patch(
            self._detail_url(self.other_business),
            {"name": "Forbidden"},
            format="json",
        )

        self.assertEqual(get_response.status_code, 404)
        self.assertEqual(patch_response.status_code, 404)

    def test_valid_logo_upload_succeeds(self):
        self.client.force_authenticate(self.owner)

        response = self.client.patch(
            self._detail_url(),
            {"logo": uploaded_image()},
            format="multipart",
        )

        self.assertEqual(response.status_code, 200)
        self.business.refresh_from_db()
        self.assertTrue(self.business.logo.name)
        self.assertTrue(default_storage.exists(self.business.logo.name))

    def test_invalid_image_is_rejected(self):
        self.client.force_authenticate(self.owner)
        invalid = SimpleUploadedFile(
            "logo.jpg",
            b"not an image",
            content_type="image/jpeg",
        )

        response = self.client.patch(
            self._detail_url(),
            {"logo": invalid},
            format="multipart",
        )

        self.assertEqual(response.status_code, 400)

    def test_oversized_image_is_rejected(self):
        self.client.force_authenticate(self.owner)
        stream = io.BytesIO()
        Image.effect_noise((2500, 2500), 100).save(stream, format="PNG")
        oversized = SimpleUploadedFile(
            "logo.png",
            stream.getvalue(),
            content_type="image/png",
        )
        self.assertGreater(oversized.size, 5 * 1024 * 1024)

        response = self.client.patch(
            self._detail_url(),
            {"logo": oversized},
            format="multipart",
        )

        self.assertEqual(response.status_code, 400)

    def test_logo_replacement_deletes_old_file_after_commit(self):
        self.client.force_authenticate(self.owner)
        self.business.logo.save(
            "old-logo.jpg",
            uploaded_image("old-logo.jpg"),
            save=True,
        )
        old_name = self.business.logo.name

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.patch(
                self._detail_url(),
                {"logo": uploaded_image("new-logo.jpg")},
                format="multipart",
            )

        self.assertEqual(response.status_code, 200)
        self.business.refresh_from_db()
        self.assertNotEqual(self.business.logo.name, old_name)
        self.assertFalse(default_storage.exists(old_name))

    def test_logo_removal_deletes_old_file_after_commit(self):
        self.client.force_authenticate(self.owner)
        self.business.logo.save(
            "old-logo.jpg",
            uploaded_image("old-logo.jpg"),
            save=True,
        )
        old_name = self.business.logo.name

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.patch(
                self._detail_url(),
                {"logo": ""},
                format="multipart",
            )

        self.assertEqual(response.status_code, 200)
        self.business.refresh_from_db()
        self.assertFalse(self.business.logo)
        self.assertFalse(default_storage.exists(old_name))


class StorefrontApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(
            email="store-owner@example.com",
            password="test-password",
        )
        self.admin = User.objects.create_user(
            email="store-admin@example.com",
            password="test-password",
        )
        self.cashier = User.objects.create_user(
            email="store-cashier@example.com",
            password="test-password",
        )
        self.viewer = User.objects.create_user(
            email="store-viewer@example.com",
            password="test-password",
        )
        self.other_owner = User.objects.create_user(
            email="other-store-owner@example.com",
            password="test-password",
        )

        self.business = Business.objects.create(
            name="Public Shop",
            default_currency_code="LKR",
        )
        self.other_business = Business.objects.create(
            name="Other Public Shop",
            default_currency_code="USD",
        )
        self._membership(self.owner, self.business, "owner")
        self._membership(self.admin, self.business, "admin")
        self._membership(self.cashier, self.business, "cashier")
        self._membership(self.viewer, self.business, "viewer")
        self._membership(self.other_owner, self.other_business, "owner")

        self.branch = Branch.objects.create(
            business=self.business,
            branch_code="MAIN",
            name="Main",
        )
        self.other_branch = Branch.objects.create(
            business=self.business,
            branch_code="SECOND",
            name="Second",
        )
        self.other_business_branch = Branch.objects.create(
            business=self.other_business,
            branch_code="OTHER",
            name="Other",
        )

        self.storefront = Storefront.objects.create(
            business=self.business,
            public_slug="public-shop",
            is_enabled=True,
            fulfillment_branch=self.branch,
            public_description="Public description",
            public_address="Public address",
        )
        Storefront.objects.create(
            business=self.other_business,
            public_slug="other-shop",
            is_enabled=True,
            fulfillment_branch=self.other_business_branch,
        )

        self.category = ItemCategory.objects.create(
            business=self.business,
            name="Active Category",
        )
        self.inactive_category = ItemCategory.objects.create(
            business=self.business,
            name="Inactive Category",
            is_active=False,
        )
        self.unit = UnitOfMeasure.objects.create(
            business=self.business,
            name="Pieces",
            abbreviation="PCS",
            decimal_places=3,
        )
        self.item = Item.objects.create(
            business=self.business,
            item_code="PUBLIC-001",
            barcode="PUBLIC-BARCODE",
            name="Public Coffee",
            description="Fresh coffee",
            category=self.category,
            unit=self.unit,
            cost_price=Decimal("20.00"),
            selling_price=Decimal("120.00"),
            wholesale_price=Decimal("80.00"),
            minimum_stock=Decimal("5.000"),
        )
        self.no_stock_item = Item.objects.create(
            business=self.business,
            item_code="PUBLIC-002",
            name="No Stock Coffee",
            description="No stock",
            category=self.category,
            unit=self.unit,
            cost_price=Decimal("10.00"),
            selling_price=Decimal("90.00"),
            wholesale_price=Decimal("60.00"),
        )
        self.inactive_item = Item.objects.create(
            business=self.business,
            item_code="PUBLIC-003",
            name="Inactive Coffee",
            category=self.category,
            unit=self.unit,
            selling_price=Decimal("50.00"),
            is_active=False,
        )
        self.inactive_category_item = Item.objects.create(
            business=self.business,
            item_code="PUBLIC-004",
            name="Inactive Category Coffee",
            category=self.inactive_category,
            unit=self.unit,
            selling_price=Decimal("50.00"),
        )
        self.other_business_item = Item.objects.create(
            business=self.other_business,
            item_code="OTHER-001",
            name="Other Business Coffee",
            category=ItemCategory.objects.create(
                business=self.other_business,
                name="Other Category",
            ),
            unit=UnitOfMeasure.objects.create(
                business=self.other_business,
                name="Pieces",
                abbreviation="PCS",
            ),
            selling_price=Decimal("200.00"),
        )

        StockBalance.objects.create(
            item=self.item,
            branch=self.branch,
            quantity=Decimal("10.000"),
            reserved_quantity=Decimal("2.000"),
        )
        StockBalance.objects.create(
            item=self.item,
            branch=self.other_branch,
            quantity=Decimal("100.000"),
            reserved_quantity=Decimal("0.000"),
        )

    def _membership(self, user, business, role):
        BusinessMembership.objects.create(
            business=business,
            user=user,
            role=role,
            status=BusinessMembership.Status.ACTIVE,
        )

    def test_enabled_storefront_is_publicly_accessible(self):
        response = self.client.get(
            "/api/public/storefronts/public-shop/"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["business_name"], "Public Shop")
        self.assertEqual(response.data["currency_code"], "LKR")
        self.assertNotIn("email", response.data)
        self.assertNotIn("phone", response.data)
        self.assertNotIn("registration_number", response.data)

    def test_public_directory_returns_only_eligible_storefronts(self):
        invalid_business = Business.objects.create(
            name="Invalid Branch Store",
        )
        inactive_branch_business = Business.objects.create(
            name="Inactive Branch Store",
        )
        invalid_branch = Branch.objects.create(
            business=self.other_business,
            branch_code="CROSS",
            name="Cross Business",
        )
        inactive_branch = Branch.objects.create(
            business=inactive_branch_business,
            branch_code="INACTIVE",
            name="Inactive",
            is_active=False,
        )
        Storefront.objects.bulk_create([
            Storefront(
                business=inactive_branch_business,
                public_slug="cross-business",
                is_enabled=True,
                fulfillment_branch=invalid_branch,
            ),
            Storefront(
                business=invalid_business,
                public_slug="inactive-branch",
                is_enabled=True,
                fulfillment_branch=inactive_branch,
            ),
        ])

        response = self.client.get("/api/public/storefronts/")

        self.assertEqual(response.status_code, 200)
        slugs = {
            row["public_slug"] for row in response.data["results"]
        }
        self.assertIn("public-shop", slugs)
        self.assertIn("other-shop", slugs)
        self.assertNotIn("cross-business", slugs)
        self.assertNotIn("inactive-branch", slugs)

        self.storefront.is_enabled = False
        self.storefront.save()
        disabled_response = self.client.get(
            "/api/public/storefronts/"
        )
        disabled_slugs = {
            row["public_slug"]
            for row in disabled_response.data["results"]
        }
        self.assertNotIn("public-shop", disabled_slugs)

        self.storefront.is_enabled = True
        self.storefront.save()
        self.business.is_active = False
        self.business.save()
        inactive_response = self.client.get(
            "/api/public/storefronts/"
        )
        inactive_slugs = {
            row["public_slug"]
            for row in inactive_response.data["results"]
        }
        self.assertNotIn("public-shop", inactive_slugs)

    def test_public_directory_search_and_safe_fields(self):
        response = self.client.get(
            "/api/public/storefronts/",
            {"search": "Public Shop"},
        )

        self.assertEqual(response.status_code, 200)
        rows = response.data["results"]
        self.assertEqual(
            {row["public_slug"] for row in rows},
            {"public-shop", "other-shop"},
        )
        public_shop = next(
            row for row in rows if row["public_slug"] == "public-shop"
        )
        self.assertEqual(public_shop["business_name"], "Public Shop")
        self.assertEqual(public_shop["currency_code"], "LKR")
        self.assertNotIn("business", public_shop)
        self.assertNotIn("business_id", public_shop)
        self.assertNotIn("phone", public_shop)
        self.assertNotIn("email", public_shop)
        self.assertNotIn("registration_number", public_shop)
        self.assertNotIn("fulfillment_branch", public_shop)

    def test_disabled_inactive_and_unknown_storefronts_are_hidden(self):
        self.storefront.is_enabled = False
        self.storefront.save()
        disabled = self.client.get(
            "/api/public/storefronts/public-shop/"
        )
        self.assertEqual(disabled.status_code, 404)

        self.storefront.is_enabled = True
        self.storefront.save()
        self.business.is_active = False
        self.business.save()
        inactive = self.client.get(
            "/api/public/storefronts/public-shop/"
        )
        self.assertEqual(inactive.status_code, 404)

        self.business.is_active = True
        self.business.save()
        self.branch.is_active = False
        self.branch.save()
        inactive_branch = self.client.get(
            "/api/public/storefronts/public-shop/"
        )
        self.assertEqual(inactive_branch.status_code, 404)

        unknown = self.client.get(
            "/api/public/storefronts/unknown-store/"
        )
        self.assertEqual(unknown.status_code, 404)

    def test_public_product_list_is_safe_and_branch_isolated(self):
        response = self.client.get(
            "/api/public/storefronts/public-shop/products/"
        )

        self.assertEqual(response.status_code, 200)
        rows = response.data["results"]
        public_coffee = next(
            row for row in rows if row["id"] == str(self.item.id)
        )
        self.assertEqual(public_coffee["selling_price"], "120.00")
        self.assertEqual(public_coffee["available_quantity"], "8.000")
        self.assertEqual(public_coffee["availability_status"], "in_stock")
        self.assertEqual(public_coffee["currency_code"], "LKR")
        self.assertNotIn("cost_price", public_coffee)
        self.assertNotIn("wholesale_price", public_coffee)
        self.assertNotIn("minimum_stock", public_coffee)
        self.assertNotIn("item_code", public_coffee)
        self.assertNotIn("barcode", public_coffee)
        self.assertNotIn("business", public_coffee)

        ids = {row["id"] for row in rows}
        self.assertNotIn(str(self.inactive_item.id), ids)
        self.assertNotIn(str(self.inactive_category_item.id), ids)
        self.assertNotIn(str(self.other_business_item.id), ids)

    def test_missing_stock_balance_returns_zero_without_mutation(self):
        balance = StockBalance.objects.get(
            item=self.item,
            branch=self.branch,
        )
        original_quantity = balance.quantity
        original_reserved = balance.reserved_quantity

        response = self.client.get(
            "/api/public/storefronts/public-shop/products/"
        )
        no_stock = next(
            row
            for row in response.data["results"]
            if row["id"] == str(self.no_stock_item.id)
        )

        self.assertEqual(no_stock["available_quantity"], "0.000")
        self.assertEqual(no_stock["availability_status"], "out_of_stock")
        balance.refresh_from_db()
        self.assertEqual(balance.quantity, original_quantity)
        self.assertEqual(balance.reserved_quantity, original_reserved)

    def test_public_product_search_category_and_stock_filters(self):
        response = self.client.get(
            "/api/public/storefronts/public-shop/products/",
            {
                "search": "coffee",
                "category": str(self.category.id),
                "in_stock": "true",
                "min_price": "100",
                "max_price": "130",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row["id"] for row in response.data["results"]],
            [str(self.item.id)],
        )

    def test_public_category_and_product_detail_are_safe(self):
        category_response = self.client.get(
            "/api/public/storefronts/public-shop/categories/"
        )
        self.assertEqual(category_response.status_code, 200)
        category_ids = {
            row["id"] for row in category_response.data["results"]
        }
        self.assertIn(str(self.category.id), category_ids)
        self.assertNotIn(str(self.inactive_category.id), category_ids)

        detail_response = self.client.get(
            f"/api/public/storefronts/public-shop/products/{self.item.id}/"
        )
        self.assertEqual(detail_response.status_code, 200)
        self.assertEqual(detail_response.data["selling_price"], "120.00")
        self.assertEqual(detail_response.data["available_quantity"], "8.000")
        self.assertNotIn("cost_price", detail_response.data)
        self.assertNotIn("item_code", detail_response.data)

    def test_owner_and_admin_can_manage_storefront(self):
        self.storefront.delete()
        self.client.force_authenticate(self.owner)
        create_response = self.client.patch(
            f"/api/businesses/{self.business.id}/storefront/",
            {
                "public_slug": "managed-shop",
                "is_enabled": True,
                "fulfillment_branch": str(self.branch.id),
                "public_description": "Managed",
                "public_address": "Managed address",
            },
            format="json",
        )
        self.assertEqual(create_response.status_code, 200)
        self.assertEqual(create_response.data["public_slug"], "managed-shop")

        self.client.force_authenticate(self.admin)
        update_response = self.client.patch(
            f"/api/businesses/{self.business.id}/storefront/",
            {"public_description": "Admin updated"},
            format="json",
        )
        self.assertEqual(update_response.status_code, 200)
        self.assertEqual(
            update_response.data["public_description"],
            "Admin updated",
        )

        get_response = self.client.get(
            f"/api/businesses/{self.business.id}/storefront/"
        )
        self.assertEqual(get_response.status_code, 200)
        self.assertEqual(
            get_response.data["public_slug"],
            "managed-shop",
        )

    def test_cashier_viewer_and_cross_business_management_are_rejected(self):
        for user in (self.cashier, self.viewer):
            with self.subTest(user=user.email):
                self.client.force_authenticate(user)
                response = self.client.patch(
                    f"/api/businesses/{self.business.id}/storefront/",
                    {"public_description": "Forbidden"},
                    format="json",
                )
                self.assertEqual(response.status_code, 403)

        self.client.force_authenticate(self.owner)
        response = self.client.patch(
            f"/api/businesses/{self.other_business.id}/storefront/",
            {"public_description": "Forbidden"},
            format="json",
        )
        self.assertEqual(response.status_code, 404)

    def test_storefront_rejects_cross_business_fulfillment_branch(self):
        self.client.force_authenticate(self.owner)
        response = self.client.patch(
            f"/api/businesses/{self.business.id}/storefront/",
            {
                "fulfillment_branch": str(
                    self.other_business_branch.id
                ),
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_public_storefront_throttling_works(self):
        cache.clear()
        original_rates = ScopedRateThrottle.THROTTLE_RATES
        ScopedRateThrottle.THROTTLE_RATES = {
            "public_storefront": "1/hour",
        }
        try:
            first = self.client.get(
                "/api/public/storefronts/public-shop/"
            )
            second = self.client.get(
                "/api/public/storefronts/public-shop/"
            )
        finally:
            ScopedRateThrottle.THROTTLE_RATES = original_rates

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)

    def test_public_storefront_directory_throttling_works(self):
        cache.clear()
        original_rates = ScopedRateThrottle.THROTTLE_RATES
        ScopedRateThrottle.THROTTLE_RATES = {
            "public_storefront_list": "1/hour",
        }
        try:
            first = self.client.get("/api/public/storefronts/")
            second = self.client.get("/api/public/storefronts/")
        finally:
            ScopedRateThrottle.THROTTLE_RATES = original_rates

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)


class BusinessRegistrationAndLoginRegressionTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        Currency.objects.create(
            code="LKR",
            name="Sri Lankan Rupee",
            symbol="Rs",
        )

    def test_business_registration_contract_is_preserved(self):
        user = User.objects.create_user(
            email="registration@example.com",
            password="test-password",
        )
        self.client.force_authenticate(user)

        response = self.client.post(
            "/api/businesses/register/",
            {
                "name": "Registered Shop",
                "legal_name": "Registered Shop Ltd",
                "business_type": "retail",
                "registration_number": "REG-123",
                "email": "registered@example.com",
                "phone": "+94110000000",
                "website": "https://example.com",
                "address": "Colombo",
                "country_code": "LK",
                "timezone": "Asia/Colombo",
                "default_currency_code": "LKR",
                "first_branch_name": "Head Office",
                "first_branch_code": "HQ",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["name"], "Registered Shop")
        self.assertEqual(response.data["default_currency_code"], "LKR")

    def test_login_contract_is_preserved(self):
        User.objects.create_user(
            email="login@example.com",
            password="test-password",
        )

        response = self.client.post(
            "/api/auth/login/",
            {
                "email": "login@example.com",
                "password": "test-password",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)
