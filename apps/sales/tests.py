import threading
from datetime import datetime, timezone as datetime_timezone
from decimal import Decimal
from queue import Queue
from unittest.mock import patch

from django.db import close_old_connections, connections
from django.test import TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from apps.accounts.models import User
from apps.audit.models import AuditLog
from apps.branches.models import Branch, BranchMembership
from apps.businesses.models import Business, BusinessMembership
from apps.customers.models import Customer
from apps.inventory.models import (
    Item,
    ItemCategory,
    StockBalance,
    StockMovement,
    UnitOfMeasure,
)

from .models import (
    Sale,
    SaleItem,
    SalePayment,
    CustomerPaymentAllocation,
    CustomerPaymentReceipt,
)
from .services import (
    allocate_customer_payment_receipt_number,
    allocate_sale_invoice_number,
    customer_credit_outstanding,
)


class SalesAPITests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="sales-owner@example.com",
            password="TestPassword123!",
        )
        self.cashier = User.objects.create_user(
            email="sales-cashier@example.com",
            password="TestPassword123!",
        )
        self.viewer = User.objects.create_user(
            email="sales-viewer@example.com",
            password="TestPassword123!",
        )
        self.business = Business.objects.create(name="Sales Business")
        self.other_business = Business.objects.create(name="Other Business")

        BusinessMembership.objects.create(
            business=self.business,
            user=self.owner,
            role=BusinessMembership.Role.OWNER,
            status=BusinessMembership.Status.ACTIVE,
        )
        BusinessMembership.objects.create(
            business=self.business,
            user=self.cashier,
            role=BusinessMembership.Role.CASHIER,
            status=BusinessMembership.Status.ACTIVE,
        )
        BusinessMembership.objects.create(
            business=self.business,
            user=self.viewer,
            role=BusinessMembership.Role.VIEWER,
            status=BusinessMembership.Status.ACTIVE,
        )

        self.branch = Branch.objects.create(
            business=self.business,
            branch_code="MAIN",
            name="Main Branch",
        )
        self.unassigned_branch = Branch.objects.create(
            business=self.business,
            branch_code="OTHER",
            name="Other Branch",
        )
        BranchMembership.objects.create(
            membership=BusinessMembership.objects.get(
                business=self.business,
                user=self.cashier,
            ),
            branch=self.branch,
            is_active=True,
        )

        category = ItemCategory.objects.create(
            business=self.business,
            name="Sales Category",
        )
        unit = UnitOfMeasure.objects.create(
            business=self.business,
            name="Pieces",
            abbreviation="PCS",
            decimal_places=3,
        )
        self.item = Item.objects.create(
            business=self.business,
            item_code="SALE-ITEM",
            name="Sale Item",
            category=category,
            unit=unit,
            selling_price=Decimal("100.00"),
        )
        StockBalance.objects.create(
            item=self.item,
            branch=self.branch,
            quantity=Decimal("100.000"),
        )
        StockBalance.objects.create(
            item=self.item,
            branch=self.unassigned_branch,
            quantity=Decimal("100.000"),
        )

        self.customer = Customer.objects.create(
            business=self.business,
            customer_code="CUST-000001",
            name="Active Customer",
            credit_limit=Decimal("1000.00"),
        )
        self.inactive_customer = Customer.objects.create(
            business=self.business,
            customer_code="CUST-000002",
            name="Inactive Customer",
            is_active=False,
            credit_limit=Decimal("1000.00"),
        )

        self.url = reverse(
            "sale-list",
            kwargs={"business_id": self.business.id},
        )
        self.summary_url = reverse(
            "sale-summary",
            kwargs={"business_id": self.business.id},
        )
        self.credit_recovery_url = reverse(
            "credit-recovery-list",
            kwargs={"business_id": self.business.id},
        )
        self.credit_customer_url = reverse(
            "credit-customer-list",
            kwargs={"business_id": self.business.id},
        )
        self.client.force_authenticate(user=self.owner)

    def create_summary_sale(
        self,
        *,
        sale_date,
        total="100.00",
        status=Sale.Status.COMPLETED,
        branch=None,
    ):
        return Sale.objects.create(
            business=self.business,
            branch=branch or self.branch,
            invoice_number=f"SUMMARY-{Sale.objects.count()}",
            status=status,
            sale_date=sale_date,
            subtotal=Decimal(total),
            discount_total=Decimal("0.00"),
            total=Decimal(total),
            paid_total=Decimal(total),
            outstanding_balance=Decimal("0.00"),
        )

    def payload(
        self,
        *,
        customer=None,
        quantity="1.000",
        unit_selling_price="100.00",
        payments=None,
        branch=None,
    ):
        return {
            "branch": str(branch.id if branch else self.branch.id),
            "customer": str(customer.id) if customer else None,
            "items": [
                {
                    "item": str(self.item.id),
                    "quantity": quantity,
                    "unit_selling_price": unit_selling_price,
                    "discount_amount": "0.00",
                }
            ],
            "payments": (
                payments
                if payments is not None
                else [
                    {
                        "payment_method": "CASH",
                        "amount": unit_selling_price,
                        "reference_number": "",
                    }
                ]
            ),
        }

    def create_credit_sale(
        self,
        *,
        customer=None,
        branch=None,
        amount="100.00",
    ):
        customer = customer or self.customer
        response = self.client.post(
            self.url,
            self.payload(
                customer=customer,
                branch=branch,
                unit_selling_price=amount,
                payments=[
                    {
                        "payment_method": "CREDIT",
                        "amount": amount,
                    }
                ],
            ),
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        return response.data

    @patch(
        "apps.sales.api.views.timezone.now",
        return_value=datetime(
            2026,
            12,
            18,
            10,
            0,
            tzinfo=datetime_timezone.utc,
        ),
    )
    def test_daily_summary_completed_sale_today(self, _now):
        self.create_summary_sale(
            sale_date=datetime(
                2026,
                12,
                18,
                5,
                0,
                tzinfo=datetime_timezone.utc,
            ),
            total="125.50",
        )

        response = self.client.get(self.summary_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["total"], "125.50")
        self.assertEqual(response.data["currency_code"], "LKR")

    def test_daily_summary_multiple_sales_and_no_sales(self):
        self.create_summary_sale(
            sale_date=datetime(
                2026,
                12,
                18,
                5,
                0,
                tzinfo=datetime_timezone.utc,
            ),
            total="100.00",
        )
        self.create_summary_sale(
            sale_date=datetime(
                2026,
                12,
                18,
                6,
                0,
                tzinfo=datetime_timezone.utc,
            ),
            total="75.25",
        )

        response = self.client.get(
            self.summary_url,
            {"date": "2026-12-18"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["total"], "175.25")

        empty_response = self.client.get(
            self.summary_url,
            {"date": "2026-12-19"},
        )
        self.assertEqual(empty_response.data["total"], "0.00")

    def test_daily_summary_excludes_previous_date_and_cancelled_sales(self):
        self.create_summary_sale(
            sale_date=datetime(
                2026,
                12,
                17,
                10,
                0,
                tzinfo=datetime_timezone.utc,
            ),
            total="100.00",
        )
        self.create_summary_sale(
            sale_date=datetime(
                2026,
                12,
                18,
                5,
                0,
                tzinfo=datetime_timezone.utc,
            ),
            total="80.00",
            status=Sale.Status.CANCELLED,
        )

        response = self.client.get(
            self.summary_url,
            {"date": "2026-12-18"},
        )

        self.assertEqual(response.data["total"], "0.00")

    def test_daily_summary_uses_asia_colombo_date_boundary(self):
        self.create_summary_sale(
            sale_date=datetime(
                2026,
                12,
                17,
                18,
                30,
                tzinfo=datetime_timezone.utc,
            ),
            total="50.00",
        )
        self.create_summary_sale(
            sale_date=datetime(
                2026,
                12,
                17,
                18,
                29,
                tzinfo=datetime_timezone.utc,
            ),
            total="999.00",
        )

        response = self.client.get(
            self.summary_url,
            {"date": "2026-12-18"},
        )

        self.assertEqual(response.data["total"], "50.00")

    def test_daily_summary_respects_branch_restrictions(self):
        self.create_summary_sale(
            sale_date=datetime(
                2026,
                12,
                18,
                5,
                0,
                tzinfo=datetime_timezone.utc,
            ),
            total="100.00",
            branch=self.branch,
        )
        self.create_summary_sale(
            sale_date=datetime(
                2026,
                12,
                18,
                5,
                0,
                tzinfo=datetime_timezone.utc,
            ),
            total="200.00",
            branch=self.unassigned_branch,
        )
        self.client.force_authenticate(user=self.cashier)

        response = self.client.get(
            self.summary_url,
            {"date": "2026-12-18"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["total"], "100.00")

    def test_daily_summary_rejects_other_business(self):
        other_url = reverse(
            "sale-summary",
            kwargs={"business_id": self.other_business.id},
        )

        response = self.client.get(
            other_url,
            {"date": "2026-12-18"},
        )

        self.assertEqual(response.status_code, 404)

    def recovery_payload(
        self,
        *,
        sale_id,
        amount,
        idempotency_key,
        payment_method="CASH",
        branch=None,
        customer=None,
        metadata=None,
    ):
        return {
            "branch": str(branch.id if branch else self.branch.id),
            "customer": str((customer or self.customer).id),
            "idempotency_key": idempotency_key,
            "payment_method": payment_method,
            "amount": amount,
            "allocations": [
                {
                    "sale": str(sale_id),
                    "amount": amount,
                }
            ],
            **(metadata or {}),
        }

    def test_cash_sale_without_customer(self):
        response = self.client.post(
            self.url,
            self.payload(),
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertIsNone(response.data["customer"])
        self.assertEqual(response.data["paid_total"], "100.00")
        self.assertEqual(response.data["outstanding_balance"], "0.00")
        self.assertEqual(SaleItem.objects.count(), 1)
        self.assertEqual(SalePayment.objects.count(), 1)

        balance = StockBalance.objects.get(
            item=self.item,
            branch=self.branch,
        )
        self.assertEqual(balance.quantity, Decimal("99.000"))

    def test_cash_sale_with_customer(self):
        response = self.client.post(
            self.url,
            self.payload(customer=self.customer),
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(str(response.data["customer"]), str(self.customer.id))
        self.assertEqual(Sale.objects.count(), 1)

    def test_credit_sale_without_customer_rejected(self):
        response = self.client.post(
            self.url,
            self.payload(
                payments=[
                    {
                        "payment_method": "CREDIT",
                        "amount": "100.00",
                    }
                ]
            ),
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("customer", response.data)
        self.assertEqual(Sale.objects.count(), 0)

    def test_credit_sale_with_inactive_customer_rejected(self):
        response = self.client.post(
            self.url,
            self.payload(
                customer=self.inactive_customer,
                payments=[
                    {
                        "payment_method": "CREDIT",
                        "amount": "100.00",
                    }
                ],
            ),
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("customer", response.data)
        self.assertEqual(Sale.objects.count(), 0)

    def test_valid_credit_sale_and_partial_payment(self):
        response = self.client.post(
            self.url,
            self.payload(
                customer=self.customer,
                payments=[
                    {
                        "payment_method": "CASH",
                        "amount": "40.00",
                    },
                    {
                        "payment_method": "CREDIT",
                        "amount": "60.00",
                    },
                ],
            ),
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["paid_total"], "40.00")
        self.assertEqual(response.data["outstanding_balance"], "60.00")
        self.assertEqual(
            SalePayment.objects.filter(
                sale_id=response.data["id"],
                payment_method=SalePayment.PaymentMethod.CREDIT,
            ).count(),
            1,
        )

    def test_credit_limit_is_enforced(self):
        self.customer.credit_limit = Decimal("100.00")
        self.customer.save(update_fields=["credit_limit"])

        first = self.client.post(
            self.url,
            self.payload(
                customer=self.customer,
                unit_selling_price="50.00",
                payments=[
                    {
                        "payment_method": "CREDIT",
                        "amount": "50.00",
                    }
                ],
            ),
            format="json",
        )
        self.assertEqual(first.status_code, 201)

        response = self.client.post(
            self.url,
            self.payload(
                customer=self.customer,
                unit_selling_price="60.00",
                payments=[
                    {
                        "payment_method": "CREDIT",
                        "amount": "60.00",
                    }
                ],
            ),
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("payments", response.data)
        self.assertEqual(Sale.objects.count(), 1)

    def test_insufficient_stock_rejected(self):
        response = self.client.post(
            self.url,
            self.payload(quantity="101.000"),
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Sale.objects.count(), 0)
        self.assertEqual(SaleItem.objects.count(), 0)
        self.assertEqual(SalePayment.objects.count(), 0)
        self.assertEqual(
            StockMovement.objects.filter(
                item=self.item,
                branch=self.branch,
                movement_type=StockMovement.MovementType.SALE,
            ).count(),
            0,
        )

    def test_failed_sale_rolls_back_all_changes(self):
        with patch(
            "apps.sales.services.record_stock_movement",
            side_effect=RuntimeError("Simulated stock failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    self.url,
                    self.payload(),
                    format="json",
                )

        self.assertEqual(Sale.objects.count(), 0)
        self.assertEqual(SaleItem.objects.count(), 0)
        self.assertEqual(SalePayment.objects.count(), 0)
        self.assertEqual(
            StockBalance.objects.get(
                item=self.item,
                branch=self.branch,
            ).quantity,
            Decimal("100.000"),
        )

    def test_payment_totals_must_match_sale_total(self):
        for amount in ["50.00", "150.00"]:
            response = self.client.post(
                self.url,
                self.payload(
                    payments=[
                        {
                            "payment_method": "CASH",
                            "amount": amount,
                        }
                    ]
                ),
                format="json",
            )
            self.assertEqual(response.status_code, 400)
            self.assertIn("payments", response.data)

        response = self.client.post(
            self.url,
            self.payload(payments=[]),
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Sale.objects.count(), 0)

    def test_cash_payment_stores_received_amount_and_change(self):
        response = self.client.post(
            self.url,
            self.payload(
                payments=[
                    {
                        "payment_method": "CASH",
                        "paid_amount": "100.00",
                        "amount_received": "120.00",
                        "change_given": "20.00",
                    }
                ],
            ),
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        payment = SalePayment.objects.get(sale_id=response.data["id"])
        self.assertEqual(payment.amount, Decimal("100.00"))
        self.assertEqual(payment.amount_received, Decimal("120.00"))
        self.assertEqual(payment.change_given, Decimal("20.00"))
        self.assertEqual(response.data["payments"][0]["paid_amount"], "100.00")

    def test_card_payment_stores_safe_metadata(self):
        response = self.client.post(
            self.url,
            self.payload(
                payments=[
                    {
                        "payment_method": "CARD",
                        "amount": "100.00",
                        "card_brand": "VISA",
                        "card_last_four": "1234",
                        "transaction_reference": "TXN-123",
                        "terminal_slip_number": "SLIP-456",
                    }
                ],
            ),
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        payment = SalePayment.objects.get(sale_id=response.data["id"])
        self.assertEqual(payment.card_brand, "VISA")
        self.assertEqual(payment.card_last_four, "1234")
        self.assertEqual(payment.transaction_reference, "TXN-123")
        self.assertEqual(payment.terminal_slip_number, "SLIP-456")

    def test_split_cash_card_and_credit_payment(self):
        response = self.client.post(
            self.url,
            self.payload(
                customer=self.customer,
                payments=[
                    {
                        "payment_method": "CASH",
                        "amount": "40.00",
                        "amount_received": "50.00",
                        "change_given": "10.00",
                    },
                    {
                        "payment_method": "CARD",
                        "amount": "30.00",
                        "card_brand": "MASTERCARD",
                        "card_last_four": "5678",
                        "transaction_reference": "TXN-789",
                        "terminal_slip_number": "SLIP-789",
                    },
                    {
                        "payment_method": "CREDIT",
                        "amount": "30.00",
                    },
                ],
            ),
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["paid_total"], "70.00")
        self.assertEqual(response.data["outstanding_balance"], "30.00")
        self.assertEqual(
            SalePayment.objects.filter(sale_id=response.data["id"]).count(),
            3,
        )
        credit_payment = SalePayment.objects.get(
            sale_id=response.data["id"],
            payment_method=SalePayment.PaymentMethod.CREDIT,
        )
        self.assertEqual(credit_payment.credit_outstanding, Decimal("30.00"))

    def test_invalid_cash_change_and_card_last_four_rejected(self):
        invalid_cash = self.client.post(
            self.url,
            self.payload(
                payments=[
                    {
                        "payment_method": "CASH",
                        "amount": "100.00",
                        "amount_received": "120.00",
                        "change_given": "10.00",
                    }
                ],
            ),
            format="json",
        )
        self.assertEqual(invalid_cash.status_code, 400)
        self.assertIn("change_given", invalid_cash.data["payments"][0])

        invalid_card = self.client.post(
            self.url,
            self.payload(
                payments=[
                    {
                        "payment_method": "CARD",
                        "amount": "100.00",
                        "card_brand": "VISA",
                        "card_last_four": "123456",
                    }
                ],
            ),
            format="json",
        )
        self.assertEqual(invalid_card.status_code, 400)
        self.assertIn("card_last_four", invalid_card.data["payments"][0])
        self.assertEqual(Sale.objects.count(), 0)

    def test_business_and_branch_access_restrictions(self):
        other_url = reverse(
            "sale-list",
            kwargs={"business_id": self.other_business.id},
        )
        response = self.client.get(other_url)
        self.assertEqual(response.status_code, 404)

        self.client.force_authenticate(user=self.cashier)
        response = self.client.post(
            self.url,
            self.payload(branch=self.unassigned_branch),
            format="json",
        )
        self.assertEqual(response.status_code, 403, response.data)

        response = self.client.post(
            self.url,
            self.payload(),
            format="json",
        )
        self.assertEqual(response.status_code, 201)

        self.client.force_authenticate(user=self.viewer)
        response = self.client.post(
            self.url,
            self.payload(),
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_retrieve_and_filter_sales(self):
        created = self.client.post(
            self.url,
            self.payload(customer=self.customer),
            format="json",
        )
        self.assertEqual(created.status_code, 201)

        detail_url = reverse(
            "sale-detail",
            kwargs={
                "business_id": self.business.id,
                "pk": created.data["id"],
            },
        )
        self.assertEqual(self.client.get(detail_url).status_code, 200)

        today = timezone.localdate().isoformat()
        response = self.client.get(
            self.url,
            {
                "invoice_number": created.data["invoice_number"],
                "customer": str(self.customer.id),
                "status": "completed",
                "date": today,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)

    def test_partial_credit_recovery_preserves_original_sale(self):
        sale = self.create_credit_sale(amount="100.00")
        original_payment_count = SalePayment.objects.count()

        response = self.client.post(
            self.credit_recovery_url,
            self.recovery_payload(
                sale_id=sale["id"],
                amount="40.00",
                idempotency_key="partial-1",
                metadata={
                    "amount_received": "50.00",
                    "change_given": "10.00",
                },
            ),
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["receipt_number"], "REC-000001")
        self.assertEqual(response.data["amount"], "40.00")
        self.assertEqual(len(response.data["allocations"]), 1)
        self.assertEqual(
            CustomerPaymentAllocation.objects.get(
                receipt_id=response.data["id"],
            ).amount,
            Decimal("40.00"),
        )
        self.assertEqual(
            customer_credit_outstanding(self.customer),
            Decimal("60.00"),
        )

        original_sale = Sale.objects.get(id=sale["id"])
        self.assertEqual(original_sale.paid_total, Decimal("0.00"))
        self.assertEqual(original_sale.outstanding_balance, Decimal("100.00"))
        self.assertEqual(SalePayment.objects.count(), original_payment_count)
        self.assertEqual(
            AuditLog.objects.filter(
                action="credit_recovery.created",
                object_id=response.data["id"],
            ).count(),
            1,
        )

    def test_multiple_invoice_allocations_and_full_recovery(self):
        first = self.create_credit_sale(amount="70.00")
        second = self.create_credit_sale(amount="50.00")
        response = self.client.post(
            self.credit_recovery_url,
            {
                "branch": str(self.branch.id),
                "customer": str(self.customer.id),
                "idempotency_key": "multiple-invoices",
                "payment_method": "BANK_TRANSFER",
                "amount": "120.00",
                "bank_name": "Bank A",
                "transfer_reference": "TR-123",
                "allocations": [
                    {"sale": first["id"], "amount": "70.00"},
                    {"sale": second["id"], "amount": "50.00"},
                ],
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            CustomerPaymentAllocation.objects.filter(
                receipt_id=response.data["id"],
            ).count(),
            2,
        )
        self.assertEqual(
            customer_credit_outstanding(self.customer),
            Decimal("0"),
        )

        overpayment = self.client.post(
            self.credit_recovery_url,
            self.recovery_payload(
                sale_id=first["id"],
                amount="1.00",
                idempotency_key="overpayment",
            ),
            format="json",
        )
        self.assertEqual(overpayment.status_code, 400)

    def test_card_and_bank_transfer_metadata_are_stored(self):
        card_sale = self.create_credit_sale(amount="50.00")
        card_response = self.client.post(
            self.credit_recovery_url,
            self.recovery_payload(
                sale_id=card_sale["id"],
                amount="50.00",
                idempotency_key="card-payment",
                payment_method="CARD",
                metadata={
                    "card_brand": "VISA",
                    "card_last_four": "1234",
                },
            ),
            format="json",
        )
        self.assertEqual(card_response.status_code, 201)
        card_receipt = CustomerPaymentReceipt.objects.get(
            id=card_response.data["id"],
        )
        self.assertEqual(card_receipt.card_brand, "VISA")
        self.assertEqual(card_receipt.card_last_four, "1234")

        bank_sale = self.create_credit_sale(amount="60.00")
        bank_response = self.client.post(
            self.credit_recovery_url,
            self.recovery_payload(
                sale_id=bank_sale["id"],
                amount="60.00",
                idempotency_key="bank-payment",
                payment_method="BANK_TRANSFER",
                metadata={
                    "bank_name": "Bank B",
                    "transfer_reference": "BT-456",
                },
            ),
            format="json",
        )
        self.assertEqual(bank_response.status_code, 201)
        bank_receipt = CustomerPaymentReceipt.objects.get(
            id=bank_response.data["id"],
        )
        self.assertEqual(bank_receipt.bank_name, "Bank B")
        self.assertEqual(bank_receipt.transfer_reference, "BT-456")

    def test_inactive_customer_can_repay_existing_credit_invoice(self):
        sale = self.create_credit_sale(amount="100.00")
        self.customer.is_active = False
        self.customer.save(update_fields=["is_active"])

        response = self.client.post(
            self.credit_recovery_url,
            self.recovery_payload(
                sale_id=sale["id"],
                amount="100.00",
                idempotency_key="inactive-repayment",
            ),
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            customer_credit_outstanding(self.customer),
            Decimal("0"),
        )

    def test_owner_can_allocate_to_authorized_cross_branch_invoice(self):
        sale = self.create_credit_sale(
            branch=self.unassigned_branch,
            amount="100.00",
        )
        response = self.client.post(
            self.credit_recovery_url,
            self.recovery_payload(
                sale_id=sale["id"],
                amount="100.00",
                idempotency_key="cross-branch",
                branch=self.branch,
            ),
            format="json",
        )

        self.assertEqual(response.status_code, 201)

    def test_unassigned_branch_invoice_is_rejected(self):
        sale = self.create_credit_sale(
            branch=self.unassigned_branch,
            amount="100.00",
        )
        self.client.force_authenticate(user=self.cashier)

        response = self.client.post(
            self.credit_recovery_url,
            self.recovery_payload(
                sale_id=sale["id"],
                amount="100.00",
                idempotency_key="unauthorized-branch",
                branch=self.branch,
            ),
            format="json",
        )

        self.assertEqual(response.status_code, 403)

    def test_duplicate_idempotency_key_returns_existing_receipt(self):
        sale = self.create_credit_sale(amount="100.00")
        payload = self.recovery_payload(
            sale_id=sale["id"],
            amount="40.00",
            idempotency_key="duplicate-1",
        )
        first = self.client.post(
            self.credit_recovery_url,
            payload,
            format="json",
        )
        second = self.client.post(
            self.credit_recovery_url,
            payload,
            format="json",
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data["id"], second.data["id"])
        self.assertEqual(CustomerPaymentReceipt.objects.count(), 1)
        self.assertEqual(CustomerPaymentAllocation.objects.count(), 1)

        conflict = self.client.post(
            self.credit_recovery_url,
            self.recovery_payload(
                sale_id=sale["id"],
                amount="50.00",
                idempotency_key="duplicate-1",
            ),
            format="json",
        )
        self.assertEqual(conflict.status_code, 400)

    def test_credit_customer_list_and_detail_show_remaining_balance(self):
        sale = self.create_credit_sale(amount="100.00")
        self.client.post(
            self.credit_recovery_url,
            self.recovery_payload(
                sale_id=sale["id"],
                amount="25.00",
                idempotency_key="customer-list",
            ),
            format="json",
        )

        response = self.client.get(self.credit_customer_url)
        self.assertEqual(response.status_code, 200)
        row = next(
            row
            for row in response.data
            if row["id"] == str(self.customer.id)
        )
        self.assertEqual(row["outstanding"], Decimal("75.00"))
        self.assertEqual(row["invoice_count"], 1)

        detail_url = reverse(
            "credit-customer-detail",
            kwargs={
                "business_id": self.business.id,
                "pk": self.customer.id,
            },
        )
        detail = self.client.get(detail_url)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["outstanding"], Decimal("75.00"))
        self.assertEqual(
            detail.data["invoices"][0]["remaining"],
            Decimal("75.00"),
        )

    def test_atomic_rollback_on_audit_failure(self):
        sale = self.create_credit_sale(amount="100.00")
        with patch(
            "apps.sales.services.AuditLog.objects.create",
            side_effect=RuntimeError("Simulated audit failure"),
        ):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    self.credit_recovery_url,
                    self.recovery_payload(
                        sale_id=sale["id"],
                        amount="40.00",
                        idempotency_key="rollback",
                    ),
                    format="json",
                )

        self.assertEqual(CustomerPaymentReceipt.objects.count(), 0)
        self.assertEqual(CustomerPaymentAllocation.objects.count(), 0)
        original = Sale.objects.get(id=sale["id"])
        self.assertEqual(original.outstanding_balance, Decimal("100.00"))


class SaleInvoiceConcurrencyTests(TransactionTestCase):
    def test_invoice_numbers_are_unique_under_concurrency(self):
        business = Business.objects.create(name="Concurrent Sales")
        results = Queue()

        def allocate():
            close_old_connections()
            try:
                results.put(allocate_sale_invoice_number(business))
            finally:
                connections.close_all()

        threads = [
            threading.Thread(target=allocate),
            threading.Thread(target=allocate),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertTrue(
            all(not thread.is_alive() for thread in threads),
            "Concurrent invoice allocation timed out.",
        )
        invoice_numbers = [
            results.get(timeout=5),
            results.get(timeout=5),
        ]
        self.assertEqual(len(set(invoice_numbers)), 2)


class CreditRecoveryConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="credit-recovery-concurrency@example.com",
            password="TestPassword123!",
        )
        self.business = Business.objects.create(name="Concurrent Credit")
        BusinessMembership.objects.create(
            business=self.business,
            user=self.user,
            role=BusinessMembership.Role.OWNER,
            status=BusinessMembership.Status.ACTIVE,
        )
        self.branch = Branch.objects.create(
            business=self.business,
            branch_code="CREDIT",
            name="Credit Branch",
        )
        self.customer = Customer.objects.create(
            business=self.business,
            customer_code="CUST-000001",
            name="Concurrent Customer",
            credit_limit=Decimal("1000.00"),
        )
        self.sale = Sale.objects.create(
            business=self.business,
            branch=self.branch,
            customer=self.customer,
            invoice_number="INV-CONCURRENT",
            status=Sale.Status.COMPLETED,
            subtotal=Decimal("100.00"),
            discount_total=Decimal("0.00"),
            total=Decimal("100.00"),
            paid_total=Decimal("0.00"),
            outstanding_balance=Decimal("100.00"),
            created_by=self.user,
        )
        self.url = reverse(
            "credit-recovery-list",
            kwargs={"business_id": self.business.id},
        )

    def test_concurrent_recovery_prevents_overpayment(self):
        barrier = threading.Barrier(2)
        results = Queue()

        def recover(key):
            close_old_connections()
            client = APIClient()
            client.force_authenticate(user=self.user)
            try:
                barrier.wait(timeout=15)
                response = client.post(
                    self.url,
                    {
                        "branch": str(self.branch.id),
                        "customer": str(self.customer.id),
                        "idempotency_key": key,
                        "payment_method": "CASH",
                        "amount": "60.00",
                        "allocations": [
                            {
                                "sale": str(self.sale.id),
                                "amount": "60.00",
                            }
                        ],
                    },
                    format="json",
                )
                results.put(response.status_code)
            except Exception as error:
                results.put(error)
            finally:
                connections.close_all()

        threads = [
            threading.Thread(target=recover, args=("concurrent-1",)),
            threading.Thread(target=recover, args=("concurrent-2",)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertTrue(
            all(not thread.is_alive() for thread in threads),
            "Concurrent credit recovery timed out.",
        )

        statuses = [results.get(timeout=5), results.get(timeout=5)]
        for result in statuses:
            if isinstance(result, Exception):
                raise result

        self.assertEqual(statuses.count(201), 1)
        self.assertEqual(statuses.count(400), 1)
        self.assertEqual(CustomerPaymentReceipt.objects.count(), 1)
        self.assertEqual(CustomerPaymentAllocation.objects.count(), 1)
        self.assertEqual(
            customer_credit_outstanding(self.customer),
            Decimal("40.00"),
        )

        self.sale.refresh_from_db()
        self.assertEqual(self.sale.paid_total, Decimal("0.00"))
        self.assertEqual(
            self.sale.outstanding_balance,
            Decimal("100.00"),
        )

    def test_receipt_numbers_are_unique_under_concurrency(self):
        results = Queue()

        def allocate():
            close_old_connections()
            try:
                results.put(
                    allocate_customer_payment_receipt_number(self.business)
                )
            finally:
                connections.close_all()

        threads = [
            threading.Thread(target=allocate),
            threading.Thread(target=allocate),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertTrue(
            all(not thread.is_alive() for thread in threads),
            "Concurrent receipt allocation timed out.",
        )
        receipt_numbers = [
            results.get(timeout=5),
            results.get(timeout=5),
        ]
        self.assertEqual(len(set(receipt_numbers)), 2)
