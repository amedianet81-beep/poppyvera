import re
import json
import hashlib
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Sum

from apps.audit.models import AuditLog
from apps.customers.models import Customer
from apps.inventory.models import StockMovement
from apps.inventory.services import record_stock_movement

from .models import (
    Sale,
    SaleInvoiceSequence,
    SaleItem,
    SalePayment,
    CustomerPaymentAllocation,
    CustomerPaymentReceipt,
    CustomerPaymentReceiptSequence,
)


INVOICE_PATTERN = re.compile(r"^INV-(\d+)$")
RECEIPT_PATTERN = re.compile(r"^REC-(\d+)$")


def _initial_invoice_sequence_value(business):
    largest = 0
    existing_numbers = Sale.objects.filter(business=business).values_list(
        "invoice_number",
        flat=True,
    )

    for invoice_number in existing_numbers:
        match = INVOICE_PATTERN.fullmatch(invoice_number or "")
        if match:
            largest = max(largest, int(match.group(1)))

    return largest + 1


def allocate_sale_invoice_number(business):
    with transaction.atomic():
        sequence, created = SaleInvoiceSequence.objects.get_or_create(
            business=business,
            defaults={
                "next_number": _initial_invoice_sequence_value(business),
            },
        )
        sequence = SaleInvoiceSequence.objects.select_for_update().get(
            pk=sequence.pk,
        )

        if created:
            sequence.next_number = max(
                sequence.next_number,
                _initial_invoice_sequence_value(business),
            )
            sequence.save(update_fields=["next_number"])

        invoice_number = f"INV-{sequence.next_number:06d}"
        sequence.next_number += 1
        sequence.save(update_fields=["next_number"])
        return invoice_number


def customer_credit_outstanding(customer):
    return sum(
        (
            sale_remaining_outstanding(sale)
            for sale in Sale.objects.filter(
                customer=customer,
                status=Sale.Status.COMPLETED,
            )
        ),
        start=Decimal("0"),
    )


def sale_remaining_outstanding(sale):
    recovered = (
        CustomerPaymentAllocation.objects.filter(sale=sale).aggregate(
            total=Sum("amount")
        )["total"]
        or Decimal("0")
    )
    return max(sale.outstanding_balance - recovered, Decimal("0"))


def _initial_receipt_sequence_value(business):
    largest = 0
    existing_numbers = CustomerPaymentReceipt.objects.filter(
        business=business,
    ).values_list("receipt_number", flat=True)

    for receipt_number in existing_numbers:
        match = RECEIPT_PATTERN.fullmatch(receipt_number or "")
        if match:
            largest = max(largest, int(match.group(1)))

    return largest + 1


def allocate_customer_payment_receipt_number(business):
    with transaction.atomic():
        sequence, created = CustomerPaymentReceiptSequence.objects.get_or_create(
            business=business,
            defaults={
                "next_number": _initial_receipt_sequence_value(business),
            },
        )
        sequence = CustomerPaymentReceiptSequence.objects.select_for_update().get(
            pk=sequence.pk,
        )

        if created:
            sequence.next_number = max(
                sequence.next_number,
                _initial_receipt_sequence_value(business),
            )
            sequence.save(update_fields=["next_number"])

        while True:
            receipt_number = f"REC-{sequence.next_number:06d}"
            sequence.next_number += 1
            if not CustomerPaymentReceipt.objects.filter(
                business=business,
                receipt_number=receipt_number,
            ).exists():
                sequence.save(update_fields=["next_number"])
                return receipt_number


def build_credit_recovery_request_hash(
    *,
    customer_id,
    branch_id,
    amount,
    payment_method,
    metadata,
    allocations,
):
    payload = {
        "customer_id": str(customer_id),
        "branch_id": str(branch_id),
        "amount": str(amount),
        "payment_method": payment_method,
        "metadata": {
            key: str(value) if value is not None else None
            for key, value in metadata.items()
        },
        "allocations": sorted(
            [
                {
                    "sale_id": str(allocation["sale"].id),
                    "amount": str(allocation["amount"]),
                }
                for allocation in allocations
            ],
            key=lambda allocation: allocation["sale_id"],
        ),
    }
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def create_credit_recovery(
    *,
    business,
    branch,
    customer,
    payment_method,
    amount,
    metadata,
    allocations,
    idempotency_key,
    request_hash,
    user,
    permitted_branch_ids,
    ip_address=None,
):
    try:
        return _create_credit_recovery(
            business=business,
            branch=branch,
            customer=customer,
            payment_method=payment_method,
            amount=amount,
            metadata=metadata,
            allocations=allocations,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            user=user,
            permitted_branch_ids=permitted_branch_ids,
            ip_address=ip_address,
        )
    except IntegrityError:
        existing = CustomerPaymentReceipt.objects.filter(
            business=business,
            idempotency_key=idempotency_key,
        ).first()
        if existing is not None:
            if existing.request_hash != request_hash:
                raise ValueError(
                    "The idempotency key was already used with a different request."
                )
            return existing, False
        raise


def _create_credit_recovery(
    *,
    business,
    branch,
    customer,
    payment_method,
    amount,
    metadata,
    allocations,
    idempotency_key,
    request_hash,
    user,
    permitted_branch_ids,
    ip_address=None,
):
    with transaction.atomic():
        existing = CustomerPaymentReceipt.objects.select_for_update().filter(
            business=business,
            idempotency_key=idempotency_key,
        ).first()

        if existing is not None:
            if existing.request_hash != request_hash:
                raise ValueError(
                    "The idempotency key was already used with a different request."
                )
            return existing, False

        Customer.objects.select_for_update().get(pk=customer.pk)

        sale_ids = [allocation["sale"].id for allocation in allocations]
        sales = {
            sale.id: sale
            for sale in Sale.objects.select_for_update().filter(
                id__in=sale_ids,
            ).order_by("id")
        }

        if len(sales) != len(set(sale_ids)):
            raise ValueError("One or more invoices were not found.")

        allocation_total = Decimal("0")
        for allocation in allocations:
            sale = sales[allocation["sale"].id]
            if (
                sale.business_id != business.id
                or sale.customer_id != customer.id
                or sale.status != Sale.Status.COMPLETED
            ):
                raise ValueError(
                    "The invoice does not belong to this customer and business."
                )
            if sale.branch_id not in permitted_branch_ids:
                raise ValueError(
                    "You do not have permission to access this invoice branch."
                )

            remaining = sale_remaining_outstanding(sale)
            if allocation["amount"] > remaining:
                raise ValueError(
                    "An allocation exceeds the invoice's remaining balance."
                )
            allocation_total += allocation["amount"]

        if allocation_total != amount:
            raise ValueError(
                "Allocation total must equal the receipt amount."
            )

        receipt_number = allocate_customer_payment_receipt_number(business)
        receipt = CustomerPaymentReceipt.objects.create(
            business=business,
            branch=branch,
            customer=customer,
            receipt_number=receipt_number,
            payment_method=payment_method,
            amount=amount,
            amount_received=metadata.get("amount_received"),
            change_given=metadata.get("change_given", Decimal("0")),
            card_brand=metadata.get("card_brand", ""),
            card_last_four=metadata.get("card_last_four", ""),
            bank_name=metadata.get("bank_name", ""),
            transfer_reference=metadata.get("transfer_reference", ""),
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            created_by=user,
        )

        for allocation in allocations:
            CustomerPaymentAllocation.objects.create(
                receipt=receipt,
                sale=sales[allocation["sale"].id],
                amount=allocation["amount"],
            )

        AuditLog.objects.create(
            business=business,
            user=user,
            action="credit_recovery.created",
            model_name="CustomerPaymentReceipt",
            object_id=str(receipt.id),
            details={
                "receipt_number": receipt_number,
                "customer_id": str(customer.id),
                "branch_id": str(branch.id),
                "payment_method": payment_method,
                "amount": str(amount),
                "allocations": [
                    {
                        "sale_id": str(allocation["sale"].id),
                        "amount": str(allocation["amount"]),
                    }
                    for allocation in allocations
                ],
            },
            ip_address=ip_address,
        )

    return receipt, True


def create_sale(
    *,
    business,
    branch,
    customer,
    items,
    payments,
    sale_date,
    user,
    ip_address=None,
):
    with transaction.atomic():
        invoice_number = allocate_sale_invoice_number(business)
        subtotal = sum(
            (item["gross_amount"] for item in items),
            start=0,
        )
        discount_total = sum(
            (item["discount_amount"] for item in items),
            start=0,
        )
        total = subtotal - discount_total
        paid_total = sum(
            (
                payment["amount"]
                for payment in payments
                if payment["payment_method"]
                != SalePayment.PaymentMethod.CREDIT
            ),
            start=0,
        )
        outstanding_balance = sum(
            (
                payment["amount"]
                for payment in payments
                if payment["payment_method"]
                == SalePayment.PaymentMethod.CREDIT
            ),
            start=0,
        )

        sale = Sale.objects.create(
            business=business,
            branch=branch,
            customer=customer,
            invoice_number=invoice_number,
            status=Sale.Status.COMPLETED,
            sale_date=sale_date,
            subtotal=subtotal,
            discount_total=discount_total,
            total=total,
            paid_total=paid_total,
            outstanding_balance=outstanding_balance,
            created_by=user,
        )

        for item in items:
            SaleItem.objects.create(
                sale=sale,
                item=item["item"],
                item_name=item["item"].name,
                quantity=item["quantity"],
                unit_selling_price=item["unit_selling_price"],
                discount_amount=item["discount_amount"],
                line_total=item["line_total"],
            )

            record_stock_movement(
                item=item["item"],
                branch=branch,
                movement_type=StockMovement.MovementType.SALE,
                quantity=item["quantity"],
                reference_number=invoice_number,
                notes=f"Sale {invoice_number}",
                created_by=user,
            )

        for payment in payments:
            SalePayment.objects.create(
                sale=sale,
                payment_method=payment["payment_method"],
                amount=payment["amount"],
                reference_number=payment.get("reference_number", ""),
                amount_received=payment.get("amount_received"),
                change_given=payment.get("change_given", 0),
                card_brand=payment.get("card_brand", ""),
                card_last_four=payment.get("card_last_four", ""),
                transaction_reference=payment.get(
                    "transaction_reference",
                    "",
                ),
                terminal_slip_number=payment.get(
                    "terminal_slip_number",
                    "",
                ),
                credit_outstanding=payment.get(
                    "credit_outstanding",
                    0,
                ),
            )

        AuditLog.objects.create(
            business=business,
            user=user,
            action="sale.created",
            model_name="Sale",
            object_id=str(sale.id),
            details={
                "invoice_number": invoice_number,
                "branch_id": str(branch.id),
                "customer_id": str(customer.id) if customer else None,
                "total": str(total),
                "paid_total": str(paid_total),
                "outstanding_balance": str(outstanding_balance),
            },
            ip_address=ip_address,
        )

    return sale
