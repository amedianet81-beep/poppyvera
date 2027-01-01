

import threading
import tempfile
from io import BytesIO
from pathlib import Path
from queue import Queue
from decimal import Decimal

from django.urls import reverse
from django.db import close_old_connections, connections, transaction
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TransactionTestCase, override_settings
from unittest.mock import patch
from rest_framework.test import APITestCase, APIClient
from PIL import Image

from apps.accounts.models import User
from apps.businesses.models import Business, BusinessMembership
from apps.branches.models import Branch, BranchMembership
from apps.inventory.models import (
    ItemCategory,
    UnitOfMeasure,
    Item,
    ItemCodeReservation,
    ItemCodeSequence,
    StockBalance,
    StockMovement,
)

class InventoryStockAPITests(APITestCase):

    def setUp(self):
        # Test user
        self.user = User.objects.create_user(
            email="inventory-test@example.com",
            password="TestPassword123!",
        )

        # Test business
        self.business = Business.objects.create(
            name="Inventory Test Business",
        )

        BusinessMembership.objects.create(
            business=self.business,
            user=self.user,
            role=BusinessMembership.Role.OWNER,
            status=BusinessMembership.Status.ACTIVE,
        )

        # Test branch
        self.branch = Branch.objects.create(
            business=self.business,
            branch_code="TEST001",
            name="Test Branch",
        )

        self.destination_branch = Branch.objects.create(
            business=self.business,
            branch_code="TEST002",
            name="Destination Branch",
        )

        # Category and unit
        self.category = ItemCategory.objects.create(
            business=self.business,
            name="Test Category",
        )

        self.unit = UnitOfMeasure.objects.create(
            business=self.business,
            name="Pieces",
            abbreviation="PCS",
            decimal_places=3,
        )

        # Test item
        self.item = Item.objects.create(
            business=self.business,
            item_code="TEST001",
            name="Test Product",
            category=self.category,
            unit=self.unit,
            cost_price=80,
            selling_price=100,
            wholesale_price=90,
        )

        self.client.force_authenticate(user=self.user)

        self.balance_url = reverse(
            "stock-balance-list",
            kwargs={"business_id": self.business.id},
        )

        self.movement_url = reverse(
            "stock-movement-list",
            kwargs={"business_id": self.business.id},
        )

        self.transaction_url = reverse(
            "stock-transaction",
            kwargs={"business_id": self.business.id},
        )

        self.item_url = reverse(
            "item-list",
            kwargs={"business_id": self.business.id},
        )

        self.reserve_code_url = reverse(
            "item-code-reservation",
            kwargs={"business_id": self.business.id},
        )

    def create_opening_stock(self, quantity="100.000"):
        return self.client.post(
            self.transaction_url,
            {
                "movement_type": "OPENING",
                "item": str(self.item.id),
                "branch": str(self.branch.id),
                "quantity": quantity,
            },
            format="json",
        )

    def create_item(self, **overrides):
        data = {
            "name": "New Product",
            "category": str(self.category.id),
            "unit": str(self.unit.id),
            "cost_price": "80.00",
            "selling_price": "100.00",
            "wholesale_price": "90.00",
            "minimum_stock": "5.000",
        }
        data.update(overrides)
        return self.client.post(self.item_url, data, format="json")

    def test_item_code_reservation_is_business_scoped_and_sequential(self):
        response = self.client.post(self.reserve_code_url, {}, format="json")

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["item_code"], "ITEM-000001")
        self.assertTrue(
            ItemCodeReservation.objects.filter(
                id=response.data["reservation_id"],
                business=self.business,
                code="ITEM-000001",
                consumed_at__isnull=True,
            ).exists()
        )

        second_response = self.client.post(
            self.reserve_code_url,
            {},
            format="json",
        )

        self.assertEqual(second_response.status_code, 201)
        self.assertEqual(second_response.data["item_code"], "ITEM-000002")

    def test_existing_codes_are_preserved_and_manual_codes_remain_supported(self):
        manual_response = self.create_item(item_code="MANUAL-001")

        self.assertEqual(manual_response.status_code, 201)
        self.assertEqual(manual_response.data["item_code"], "MANUAL-001")
        self.assertTrue(Item.objects.filter(item_code="TEST001").exists())

        generated_response = self.create_item()

        self.assertEqual(generated_response.status_code, 201)
        self.assertEqual(generated_response.data["item_code"], "ITEM-000001")

    def test_reserved_code_is_consumed_only_after_item_creation(self):
        reservation_response = self.client.post(
            self.reserve_code_url,
            {},
            format="json",
        )
        reservation_id = reservation_response.data["reservation_id"]

        invalid_response = self.create_item(
            item_code_reservation=reservation_id,
            category="not-a-uuid",
        )

        self.assertEqual(invalid_response.status_code, 400)
        self.assertTrue(
            ItemCodeReservation.objects.filter(
                id=reservation_id,
                consumed_at__isnull=True,
            ).exists()
        )

        valid_response = self.create_item(
            item_code_reservation=reservation_id,
        )

        self.assertEqual(valid_response.status_code, 201)
        self.assertEqual(valid_response.data["item_code"], "ITEM-000001")
        self.assertTrue(
            ItemCodeReservation.objects.filter(
                id=reservation_id,
                consumed_at__isnull=False,
            ).exists()
        )

    def test_duplicate_item_code_and_barcode_return_field_errors(self):
        first_response = self.create_item(
            item_code="DUPLICATE-001",
            barcode="955000000001",
        )
        self.assertEqual(first_response.status_code, 201)

        duplicate_code = self.create_item(item_code="DUPLICATE-001")
        self.assertEqual(duplicate_code.status_code, 400)
        self.assertIn("item_code", duplicate_code.data)

        duplicate_barcode = self.create_item(
            item_code="DUPLICATE-002",
            barcode="955000000001",
        )
        self.assertEqual(duplicate_barcode.status_code, 400)
        self.assertIn("barcode", duplicate_barcode.data)

    def test_manual_item_code_and_barcode_update_validation(self):
        created = self.create_item(
            item_code="UPDATE-001",
            barcode="955000000002",
        )
        self.assertEqual(created.status_code, 201)

        other = self.create_item(
            item_code="UPDATE-002",
            barcode="955000000003",
        )
        self.assertEqual(other.status_code, 201)

        detail_url = reverse(
            "item-detail",
            kwargs={
                "business_id": self.business.id,
                "pk": created.data["id"],
            },
        )
        response = self.client.patch(
            detail_url,
            {"barcode": "955000000003"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("barcode", response.data)

    def test_generated_sequence_isolated_between_businesses(self):
        other_business = Business.objects.create(name="Second Business")
        BusinessMembership.objects.create(
            business=other_business,
            user=self.user,
            role=BusinessMembership.Role.OWNER,
            status=BusinessMembership.Status.ACTIVE,
        )
        other_category = ItemCategory.objects.create(
            business=other_business,
            name="Other Category",
        )
        other_unit = UnitOfMeasure.objects.create(
            business=other_business,
            name="Other Unit",
            abbreviation="OTH",
        )
        other_url = reverse(
            "item-list",
            kwargs={"business_id": other_business.id},
        )

        response = self.client.post(
            other_url,
            {
                "name": "Other Product",
                "category": str(other_category.id),
                "unit": str(other_unit.id),
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["item_code"], "ITEM-000001")

    def test_stock_balance_list(self):
        StockBalance.objects.create(
            item=self.item,
            branch=self.branch,
            quantity=100,
            reserved_quantity=10,
        )

        response = self.client.get(self.balance_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(
            Decimal(response.data[0]["available_quantity"]),
            Decimal("90.000"),
        )

    def test_stock_movement_list(self):
        self.create_opening_stock()

        response = self.client.get(self.movement_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)

    def test_unauthenticated_user_cannot_access_stock(self):
        self.client.force_authenticate(user=None)

        response = self.client.get(self.balance_url)

        self.assertEqual(response.status_code, 401)

    def test_opening_stock_success(self):
        response = self.create_opening_stock("100.000")

        self.assertEqual(response.status_code, 201)

        balance = StockBalance.objects.get(
            item=self.item,
            branch=self.branch,
        )

        self.assertEqual(balance.quantity, Decimal("100.000"))

        self.assertEqual(
            StockMovement.objects.filter(
                item=self.item,
                branch=self.branch,
            ).count(),
            1,
        )

    def test_duplicate_opening_stock_rejected(self):
        first_response = self.create_opening_stock("100.000")

        self.assertEqual(first_response.status_code, 201)

        second_response = self.create_opening_stock("50.000")

        self.assertEqual(second_response.status_code, 400)

        balance = StockBalance.objects.get(
            item=self.item,
            branch=self.branch,
        )

        self.assertEqual(balance.quantity, Decimal("100.000"))

    def test_sale_reduces_stock(self):
        self.create_opening_stock("100.000")

        response = self.client.post(
            self.transaction_url,
            {
                "movement_type": "SALE",
                "item": str(self.item.id),
                "branch": str(self.branch.id),
                "quantity": "25.000",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)

        balance = StockBalance.objects.get(
            item=self.item,
            branch=self.branch,
        )

        self.assertEqual(balance.quantity, Decimal("75.000"))

    def test_insufficient_stock_sale_rejected(self):
        self.create_opening_stock("10.000")

        response = self.client.post(
            self.transaction_url,
            {
                "movement_type": "SALE",
                "item": str(self.item.id),
                "branch": str(self.branch.id),
                "quantity": "20.000",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

        balance = StockBalance.objects.get(
            item=self.item,
            branch=self.branch,
        )

        self.assertEqual(balance.quantity, Decimal("10.000"))

    def test_branch_transfer_success(self):
        self.create_opening_stock("100.000")

        response = self.client.post(
            self.transaction_url,
            {
                "movement_type": "TRANSFER",
                "item": str(self.item.id),
                "branch": str(self.branch.id),
                "destination_branch": str(
                    self.destination_branch.id
                ),
                "quantity": "30.000",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)

        source = StockBalance.objects.get(
            item=self.item,
            branch=self.branch,
        )

        destination = StockBalance.objects.get(
            item=self.item,
            branch=self.destination_branch,
        )

        self.assertEqual(source.quantity, Decimal("70.000"))
        self.assertEqual(destination.quantity, Decimal("30.000"))

        movements = StockMovement.objects.filter(
            transaction_id=response.data["transaction_id"]
        )

        self.assertEqual(movements.count(), 2)

    def test_viewer_cannot_create_stock_transaction(self):
        membership = BusinessMembership.objects.get(
            business=self.business,
            user=self.user,
        )

        membership.role = BusinessMembership.Role.VIEWER
        membership.save(update_fields=["role"])

        response = self.create_opening_stock()

        self.assertEqual(response.status_code, 403)

        self.assertFalse(
            StockMovement.objects.filter(
                item=self.item,
                branch=self.branch,
            ).exists()
        )

    def test_other_business_access_denied(self):
        other_business = Business.objects.create(
            name="Other Test Business",
        )

        other_url = reverse(
            "stock-balance-list",
            kwargs={"business_id": other_business.id},
        )

        response = self.client.get(other_url)

        self.assertEqual(response.status_code, 404)

    def test_cashier_cannot_create_stock_transaction(self):
        membership = BusinessMembership.objects.get(
            business=self.business,
            user=self.user,
        )
        membership.role = BusinessMembership.Role.CASHIER
        membership.save(update_fields=["role"])

        response = self.create_opening_stock()

        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            StockMovement.objects.filter(
                item=self.item,
                branch=self.branch,
            ).exists()
        )

    def test_item_from_another_business_rejected(self):
        other_business = Business.objects.create(
            name="Foreign Business",
        )
        other_category = ItemCategory.objects.create(
            business=other_business,
            name="Foreign Category",
        )
        other_unit = UnitOfMeasure.objects.create(
            business=other_business,
            name="Foreign Unit",
            abbreviation="FUNIT",
        )
        other_item = Item.objects.create(
            business=other_business,
            item_code="FOREIGN001",
            name="Foreign Product",
            category=other_category,
            unit=other_unit,
        )

        response = self.client.post(
            self.transaction_url,
            {
                "movement_type": "OPENING",
                "item": str(other_item.id),
                "branch": str(self.branch.id),
                "quantity": "10.000",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_branch_from_another_business_rejected(self):
        other_business = Business.objects.create(
            name="Foreign Branch Business",
        )
        other_branch = Branch.objects.create(
            business=other_business,
            branch_code="FOREIGN001",
            name="Foreign Branch",
        )

        response = self.client.post(
            self.transaction_url,
            {
                "movement_type": "OPENING",
                "item": str(self.item.id),
                "branch": str(other_branch.id),
                "quantity": "10.000",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_inactive_item_rejected(self):
        self.item.is_active = False
        self.item.save(update_fields=["is_active"])

        response = self.create_opening_stock()

        self.assertEqual(response.status_code, 400)

    def test_inactive_branch_rejected(self):
        self.branch.is_active = False
        self.branch.save(update_fields=["is_active"])

        response = self.create_opening_stock()

        self.assertEqual(response.status_code, 400)

    def test_transfer_to_same_branch_rejected(self):
        response = self.client.post(
            self.transaction_url,
            {
                "movement_type": "TRANSFER",
                "item": str(self.item.id),
                "branch": str(self.branch.id),
                "destination_branch": str(self.branch.id),
                "quantity": "5.000",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_sale_cannot_use_reserved_stock(self):
        StockBalance.objects.create(
            item=self.item,
            branch=self.branch,
            quantity=100,
            reserved_quantity=80,
        )

        response = self.client.post(
            self.transaction_url,
            {
                "movement_type": "SALE",
                "item": str(self.item.id),
                "branch": str(self.branch.id),
                "quantity": "25.000",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)

        balance = StockBalance.objects.get(
            item=self.item,
            branch=self.branch,
        )

        self.assertEqual(balance.quantity, Decimal("100.000"))
        self.assertEqual(balance.reserved_quantity, Decimal("80.000"))

    def test_transfer_movements_share_transaction_id(self):
        self.create_opening_stock("100.000")

        response = self.client.post(
            self.transaction_url,
            {
                "movement_type": "TRANSFER",
                "item": str(self.item.id),
                "branch": str(self.branch.id),
                "destination_branch": str(
                    self.destination_branch.id
                ),
                "quantity": "20.000",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)

        transaction_id = response.data["transaction_id"]

        movements = StockMovement.objects.filter(
            transaction_id=transaction_id
        )

        self.assertEqual(movements.count(), 2)

        movement_types = set(
            movements.values_list("movement_type", flat=True)
        )

        self.assertEqual(
            movement_types,
            {"TRANSFER_IN", "TRANSFER_OUT"},
        )

class BranchMembershipPermissionAPITests(APITestCase):
    def setUp(self):
        self.business = Business.objects.create(name="Permission Business")
        self.other_business = Business.objects.create(name="Other Business")

        self.branches = {
            "assigned": Branch.objects.create(
                business=self.business,
                branch_code="ASSIGNED",
                name="Assigned Branch",
            ),
            "unassigned": Branch.objects.create(
                business=self.business,
                branch_code="UNASSIGNED",
                name="Unassigned Branch",
            ),
        }
        self.foreign_branch = Branch.objects.create(
            business=self.other_business,
            branch_code="FOREIGN",
            name="Foreign Branch",
        )

        self.users = {}
        self.memberships = {}
        roles = {
            "owner": BusinessMembership.Role.OWNER,
            "admin": BusinessMembership.Role.ADMIN,
            "manager": BusinessMembership.Role.MANAGER,
            "cashier": BusinessMembership.Role.CASHIER,
            "sales": BusinessMembership.Role.SALES_REP,
            "viewer": BusinessMembership.Role.VIEWER,
        }
        for name, role in roles.items():
            user = User.objects.create_user(
                email=f"{name}-permissions@example.com",
                password="TestPassword123!",
            )
            membership = BusinessMembership.objects.create(
                business=self.business,
                user=user,
                role=role,
                status=BusinessMembership.Status.ACTIVE,
            )
            self.users[name] = user
            self.memberships[name] = membership

        for name in ["manager", "cashier", "sales", "viewer"]:
            BranchMembership.objects.create(
                membership=self.memberships[name],
                branch=self.branches["assigned"],
                is_active=True,
            )

        category = ItemCategory.objects.create(
            business=self.business,
            name="Permission Category",
        )
        unit = UnitOfMeasure.objects.create(
            business=self.business,
            name="Pieces",
            abbreviation="PCS",
        )
        self.item = Item.objects.create(
            business=self.business,
            item_code="PERM001",
            name="Permission Item",
            category=category,
            unit=unit,
        )
        StockBalance.objects.create(
            item=self.item,
            branch=self.branches["assigned"],
            quantity=10,
        )
        StockMovement.objects.create(
            item=self.item,
            branch=self.branches["assigned"],
            movement_type=StockMovement.MovementType.PURCHASE,
            quantity=10,
            stock_before=0,
            stock_after=10,
        )

        self.branch_url = reverse(
            "branch-list-create",
            kwargs={"business_id": self.business.id},
        )
        self.balance_url = reverse(
            "stock-balance-list",
            kwargs={"business_id": self.business.id},
        )
        self.movement_url = reverse(
            "stock-movement-list",
            kwargs={"business_id": self.business.id},
        )
        self.transaction_url = reverse(
            "stock-transaction",
            kwargs={"business_id": self.business.id},
        )

    def authenticate(self, role):
        self.client.force_authenticate(user=self.users[role])

    def test_owner_and_admin_can_access_all_active_branches(self):
        for role in ["owner", "admin"]:
            self.authenticate(role)
            response = self.client.get(self.branch_url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.data), 2)

    def test_assigned_manager_can_access_only_assigned_branch(self):
        self.authenticate("manager")
        response = self.client.get(self.branch_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [row["id"] for row in response.data],
            [str(self.branches["assigned"].id)],
        )

        response = self.client.get(
            self.balance_url,
            {"branch": str(self.branches["unassigned"].id)},
        )
        self.assertEqual(response.status_code, 404)

    def test_cashier_sales_staff_and_viewer_are_branch_scoped(self):
        for role in ["cashier", "sales", "viewer"]:
            self.authenticate(role)
            response = self.client.get(self.branch_url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.data), 1)

            response = self.client.get(
                self.movement_url,
                {"branch": str(self.branches["unassigned"].id)},
            )
            self.assertEqual(response.status_code, 404)

    def test_user_without_assignment_has_no_branch_specific_access(self):
        self.authenticate("viewer")
        BranchMembership.objects.filter(
            membership=self.memberships["viewer"],
        ).delete()

        self.assertEqual(self.client.get(self.branch_url).data, [])
        self.assertEqual(self.client.get(self.balance_url).data, [])
        self.assertEqual(self.client.get(self.movement_url).data, [])

    def test_foreign_business_branch_is_not_revealed(self):
        self.authenticate("owner")
        foreign_url = reverse(
            "branch-list-create",
            kwargs={"business_id": self.other_business.id},
        )
        response = self.client.get(foreign_url)
        self.assertEqual(response.status_code, 404)

        response = self.client.get(
            self.balance_url,
            {"branch": str(self.foreign_branch.id)},
        )
        self.assertEqual(response.status_code, 404)

    def test_unassigned_stock_transaction_is_rejected(self):
        self.authenticate("manager")
        response = self.client.post(
            self.transaction_url,
            {
                "movement_type": "PURCHASE",
                "item": str(self.item.id),
                "branch": str(self.branches["unassigned"].id),
                "quantity": "2.000",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_existing_inventory_write_restrictions_remain_intact(self):
        for role in ["cashier", "sales", "viewer"]:
            self.authenticate(role)
            response = self.client.post(
                self.transaction_url,
                {
                    "movement_type": "PURCHASE",
                    "item": str(self.item.id),
                    "branch": str(self.branches["assigned"].id),
                    "quantity": "2.000",
                },
                format="json",
            )
            self.assertEqual(response.status_code, 403)


class InventoryItemCodeConcurrencyTests(TransactionTestCase):

    reset_sequences = True

    def setUp(self):
        self.user = User.objects.create_user(
            email="item-code-concurrency@example.com",
            password="TestPassword123!",
        )
        self.business = Business.objects.create(
            name="Item Code Concurrency Business",
        )
        BusinessMembership.objects.create(
            business=self.business,
            user=self.user,
            role=BusinessMembership.Role.OWNER,
            status=BusinessMembership.Status.ACTIVE,
        )
        self.category = ItemCategory.objects.create(
            business=self.business,
            name="Concurrency Category",
        )
        self.unit = UnitOfMeasure.objects.create(
            business=self.business,
            name="Pieces",
            abbreviation="PCS",
        )
        self.item_url = reverse(
            "item-list",
            kwargs={"business_id": self.business.id},
        )

    def test_concurrent_item_creation_generates_unique_codes(self):
        barrier = threading.Barrier(2)
        results = Queue()

        def create_item(index):
            close_old_connections()
            try:
                user = User.objects.get(pk=self.user.pk)
                client = APIClient()
                client.force_authenticate(user=user)
                barrier.wait(timeout=15)
                response = client.post(
                    self.item_url,
                    {
                        "name": f"Concurrent Product {index}",
                        "category": str(self.category.id),
                        "unit": str(self.unit.id),
                    },
                    format="json",
                )
                results.put((response.status_code, response.data))
            except Exception as error:
                results.put(error)
            finally:
                connections.close_all()

        threads = [
            threading.Thread(target=create_item, args=(1,)),
            threading.Thread(target=create_item, args=(2,)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertTrue(all(not thread.is_alive() for thread in threads))
        results = [results.get(timeout=5) for _ in threads]
        for result in results:
            if isinstance(result, Exception):
                raise result

        self.assertEqual([status for status, _ in results], [201, 201])
        codes = {data["item_code"] for _, data in results}
        self.assertEqual(codes, {"ITEM-000001", "ITEM-000002"})


class InventoryConcurrencyTests(TransactionTestCase):

    reset_sequences = True

    def setUp(self):
        self.user = User.objects.create_user(
            email="concurrency-test@example.com",
            password="TestPassword123!",
        )

        self.business = Business.objects.create(
            name="Concurrency Test Business",
        )

        BusinessMembership.objects.create(
            business=self.business,
            user=self.user,
            role=BusinessMembership.Role.OWNER,
            status=BusinessMembership.Status.ACTIVE,
        )

        self.branch = Branch.objects.create(
            business=self.business,
            branch_code="CON001",
            name="Concurrency Branch",
        )
        self.destination_branch = Branch.objects.create(
            business=self.business,
            branch_code="CON002",
            name="Destination Branch",
)

        self.category = ItemCategory.objects.create(
            business=self.business,
            name="Concurrency Category",
        )

        self.unit = UnitOfMeasure.objects.create(
            business=self.business,
            name="Pieces",
            abbreviation="PCS",
            decimal_places=3,
        )

        self.item = Item.objects.create(
            business=self.business,
            item_code="CON001",
            name="Concurrency Test Item",
            category=self.category,
            unit=self.unit,
            cost_price=80,
            selling_price=100,
            wholesale_price=90,
        )

        self.transaction_url = reverse(
            "stock-transaction",
            kwargs={"business_id": self.business.id},
        )

        # Initial stock
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            self.transaction_url,
            {
                "movement_type": "OPENING",
                "item": str(self.item.id),
                "branch": str(self.branch.id),
                "quantity": "100.000",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)

    def test_concurrent_sales_cannot_make_stock_negative(self):

        barrier = threading.Barrier(2)
        results = Queue()

        user_id = self.user.pk
        item_id = self.item.pk
        branch_id = self.branch.pk
        transaction_url = self.transaction_url

        def make_sale():

            close_old_connections()

            try:
                user = User.objects.get(pk=user_id)

                client = APIClient()
                client.force_authenticate(user=user)

                barrier.wait(timeout=15)

                response = client.post(
                    transaction_url,
                    {
                        "movement_type": "SALE",
                        "item": str(item_id),
                        "branch": str(branch_id),
                        "quantity": "80.000",
                    },
                    format="json",
                )

                results.put(response.status_code)

            except Exception as exc:
                results.put(exc)

            finally:
                connections.close_all()

  
        threads = [
            threading.Thread(target=make_sale),
            threading.Thread(target=make_sale),
        ]

        for thread in threads:
            thread.start()

        for thread in threads:
            thread.join(timeout=30)

        self.assertTrue(
            all(not thread.is_alive() for thread in threads),
            "Concurrent sale test timed out.",
        )

        statuses = [results.get(timeout=5) for _ in range(2)]

        for status in statuses:
            if isinstance(status, Exception):
                raise status

        self.assertEqual(statuses.count(201), 1)
        self.assertEqual(statuses.count(400), 1)

        balance = StockBalance.objects.get(
            item=self.item,
            branch=self.branch,
        )

        self.assertEqual(
            balance.quantity,
            Decimal("20.000"),
        )

        self.assertEqual(
            StockMovement.objects.filter(
                item=self.item,
                branch=self.branch,
                movement_type="SALE",
            ).count(),
            1,
        )

    def test_transfer_rolls_back_if_second_movement_fails(self):

        original_create = StockMovement.objects.create
        call_count = 0

        def create_then_fail(*args, **kwargs):
            nonlocal call_count
            call_count += 1

            if call_count == 2:
                raise RuntimeError("Simulated transfer failure")

            return original_create(*args, **kwargs)

        with patch(
            "apps.inventory.api.views.StockMovement.objects.create",
            side_effect=create_then_fail,
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    self.transaction_url,
                    {
                        "movement_type": "TRANSFER",
                        "item": str(self.item.id),
                        "branch": str(self.branch.id),
                        "destination_branch": str(
                            self.destination_branch.id
                        ),
                        "quantity": "30.000",
                    },
                    format="json",
                )

        # Source stock must remain unchanged.
        source_balance = StockBalance.objects.get(
            item=self.item,
            branch=self.branch,
        )

        self.assertEqual(
            source_balance.quantity,
            Decimal("100.000"),
        )

        # Destination balance creation must also roll back.
        self.assertFalse(
            StockBalance.objects.filter(
                item=self.item,
                branch=self.destination_branch,
            ).exists()
        )

        # No transfer movements should remain.
        self.assertEqual(
            StockMovement.objects.filter(
                item=self.item,
                branch__in=[
                    self.branch,
                    self.destination_branch,
                ],
            ).count(),
            1,  # Only the original OPENING movement.
        )

    def test_concurrent_opposite_branch_transfers(self):

        # Give destination branch opening stock.
        opening_response = self.client.post(
            self.transaction_url,
            {
                "movement_type": "OPENING",
                "item": str(self.item.id),
                "branch": str(self.destination_branch.id),
                "quantity": "100.000",
            },
            format="json",
        )

        self.assertEqual(opening_response.status_code, 201)

        barrier = threading.Barrier(2)
        results = Queue()

        user_id = self.user.pk
        item_id = self.item.pk
        source_id = self.branch.pk
        destination_id = self.destination_branch.pk
        transaction_url = self.transaction_url

        def transfer(from_branch, to_branch, quantity):

            close_old_connections()

            try:
                user = User.objects.get(pk=user_id)

                client = APIClient()
                client.force_authenticate(user=user)

                barrier.wait(timeout=15)

                response = client.post(
                    transaction_url,
                    {
                        "movement_type": "TRANSFER",
                        "item": str(item_id),
                        "branch": str(from_branch),
                        "destination_branch": str(to_branch),
                        "quantity": quantity,
                    },
                    format="json",
                )

                results.put(response.status_code)

            except Exception as exc:
                results.put(exc)

            finally:
                connections.close_all()

        threads = [
            threading.Thread(
                target=transfer,
                args=(source_id, destination_id, "30.000"),
            ),
            threading.Thread(
                target=transfer,
                args=(destination_id, source_id, "20.000"),
            ),
        ]

        for thread in threads:
            thread.start()

        for thread in threads:
            thread.join(timeout=30)

        self.assertTrue(
            all(not thread.is_alive() for thread in threads),
            "Concurrent branch transfers timed out.",
        )

        statuses = [results.get(timeout=5) for _ in range(2)]

        for result in statuses:
            if isinstance(result, Exception):
                raise result

        self.assertEqual(statuses.count(201), 2)

        source_balance = StockBalance.objects.get(
            item=self.item,
            branch=self.branch,
        )

        destination_balance = StockBalance.objects.get(
            item=self.item,
            branch=self.destination_branch,
        )

        self.assertEqual(
            source_balance.quantity,
            Decimal("90.000"),
        )

        self.assertEqual(
            destination_balance.quantity,
            Decimal("110.000"),
        )

        self.assertEqual(
            source_balance.quantity + destination_balance.quantity,
            Decimal("200.000"),
        )

        self.assertEqual(
            StockMovement.objects.filter(
                item=self.item,
                movement_type__in=["TRANSFER_IN", "TRANSFER_OUT"],
            ).count(),
            4,
        )


class ItemImageAPITests(APITestCase):
    def setUp(self):
        self.media_root = tempfile.TemporaryDirectory()
        self.addCleanup(self.media_root.cleanup)
        self.media_override = override_settings(
            MEDIA_ROOT=self.media_root.name,
        )
        self.media_override.enable()
        self.addCleanup(self.media_override.disable)

        self.user = User.objects.create_user(
            email="item-images@example.com",
            password="TestPassword123!",
        )
        self.business = Business.objects.create(name="Image Business")
        self.other_business = Business.objects.create(name="Other Image Business")
        BusinessMembership.objects.create(
            business=self.business,
            user=self.user,
            role=BusinessMembership.Role.OWNER,
            status=BusinessMembership.Status.ACTIVE,
        )
        BusinessMembership.objects.create(
            business=self.other_business,
            user=self.user,
            role=BusinessMembership.Role.OWNER,
            status=BusinessMembership.Status.ACTIVE,
        )

        self.category = ItemCategory.objects.create(
            business=self.business,
            name="Image Category",
        )
        self.unit = UnitOfMeasure.objects.create(
            business=self.business,
            name="Pieces",
            abbreviation="PCS",
        )
        self.item = Item.objects.create(
            business=self.business,
            item_code="IMAGE-001",
            name="Image Item",
            category=self.category,
            unit=self.unit,
        )
        self.detail_url = reverse(
            "item-detail",
            kwargs={
                "business_id": self.business.id,
                "pk": self.item.id,
            },
        )
        self.client.force_authenticate(user=self.user)

    def image_upload(self, name="item.jpg", color="red"):
        buffer = BytesIO()
        Image.new("RGB", (20, 20), color=color).save(
            buffer,
            format="JPEG",
        )
        return SimpleUploadedFile(
            name,
            buffer.getvalue(),
            content_type="image/jpeg",
        )

    def test_item_without_images_returns_null_urls(self):
        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["main_image"])
        self.assertIsNone(response.data["additional_image"])

    def test_image_serialization_returns_absolute_cloudinary_url(self):
        self.item.main_image.name = "item-images/cloud-image.jpg"
        self.item.save(update_fields=["main_image"])
        cloudinary_url = (
            "https://res.cloudinary.com/test-cloud/image/upload/"
            "item-images/cloud-image.jpg"
        )

        with patch(
            "django.core.files.storage.FileSystemStorage.url",
            return_value=cloudinary_url,
        ):
            response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["main_image"], cloudinary_url)

    def test_upload_and_replace_main_image(self):
        first = self.client.patch(
            self.detail_url,
            {"main_image": self.image_upload()},
            format="multipart",
        )
        self.assertEqual(first.status_code, 200)
        self.assertIn("/media/", first.data["main_image"])

        self.item.refresh_from_db()
        old_name = self.item.main_image.name
        old_path = Path(self.media_root.name, old_name)
        self.assertTrue(old_path.exists())

        with self.captureOnCommitCallbacks(execute=True):
            replacement = self.client.patch(
                self.detail_url,
                {"main_image": self.image_upload(color="blue")},
                format="multipart",
            )

        self.assertEqual(replacement.status_code, 200)
        self.item.refresh_from_db()
        self.assertNotEqual(self.item.main_image.name, old_name)
        self.assertFalse(old_path.exists())

    def test_delete_main_image_removes_file(self):
        upload = self.client.patch(
            self.detail_url,
            {"main_image": self.image_upload()},
            format="multipart",
        )
        self.assertEqual(upload.status_code, 200)
        self.item.refresh_from_db()
        image_path = Path(self.media_root.name, self.item.main_image.name)
        self.assertTrue(image_path.exists())

        with self.captureOnCommitCallbacks(execute=True):
            deletion = self.client.patch(
                self.detail_url,
                {"main_image": None},
                format="json",
            )

        self.assertEqual(deletion.status_code, 200)
        self.assertIsNone(deletion.data["main_image"])
        self.assertFalse(image_path.exists())

    def test_invalid_image_type_and_size_are_rejected(self):
        invalid_type = self.client.patch(
            self.detail_url,
            {
                "main_image": SimpleUploadedFile(
                    "bad.txt",
                    b"not an image",
                    content_type="text/plain",
                )
            },
            format="multipart",
        )
        self.assertEqual(invalid_type.status_code, 400)
        self.assertIn("main_image", invalid_type.data)

        buffer = BytesIO()
        Image.new("RGB", (20, 20), color="red").save(
            buffer,
            format="JPEG",
        )
        oversized = buffer.getvalue() + b"x" * (5 * 1024 * 1024)
        invalid_size = self.client.patch(
            self.detail_url,
            {
                "main_image": SimpleUploadedFile(
                    "large.jpg",
                    oversized,
                    content_type="image/jpeg",
                )
            },
            format="multipart",
        )
        self.assertEqual(invalid_size.status_code, 400)
        self.assertIn("main_image", invalid_size.data)

    def test_foreign_business_item_image_is_not_accessible(self):
        foreign_item = Item.objects.create(
            business=self.other_business,
            item_code="FOREIGN-001",
            name="Foreign Image Item",
            category=ItemCategory.objects.create(
                business=self.other_business,
                name="Foreign Category",
            ),
            unit=UnitOfMeasure.objects.create(
                business=self.other_business,
                name="Foreign Pieces",
                abbreviation="FPCS",
            ),
        )
        foreign_url = reverse(
            "item-detail",
            kwargs={
                "business_id": self.business.id,
                "pk": foreign_item.id,
            },
        )

        response = self.client.get(foreign_url)

        self.assertEqual(response.status_code, 404)
