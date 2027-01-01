import re
import uuid

from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.inventory.models import (
    Item,
    ItemCodeReservation,
    ItemCodeSequence,
    StockBalance,
    StockMovement,
)


ITEM_CODE_PATTERN = re.compile(r"^ITEM-(\d+)$")


def _initial_sequence_value(business):
    largest = 0
    existing_codes = Item.objects.filter(business=business).values_list(
        "item_code",
        flat=True,
    )

    for code in existing_codes:
        match = ITEM_CODE_PATTERN.fullmatch(code or "")
        if match:
            largest = max(largest, int(match.group(1)))

    return largest + 1


def _locked_sequence(business):
    sequence, created = ItemCodeSequence.objects.get_or_create(
        business=business,
        defaults={"next_number": _initial_sequence_value(business)},
    )
    sequence = ItemCodeSequence.objects.select_for_update().get(
        pk=sequence.pk,
    )

    if created:
        sequence.next_number = max(
            sequence.next_number,
            _initial_sequence_value(business),
        )
        sequence.save(update_fields=["next_number"])

    return sequence


def allocate_item_code(business):
    with transaction.atomic():
        sequence = _locked_sequence(business)

        while True:
            code = f"ITEM-{sequence.next_number:06d}"
            sequence.next_number += 1

            if not Item.objects.filter(
                business=business,
                item_code=code,
            ).exists() and not ItemCodeReservation.objects.filter(
                business=business,
                code=code,
                consumed_at__isnull=True,
            ).exists():
                sequence.save(update_fields=["next_number"])
                return code


def _locked_stock_balance(item, branch):
    balance, _ = StockBalance.objects.get_or_create(
        item=item,
        branch=branch,
        defaults={
            "quantity": 0,
            "reserved_quantity": 0,
        },
    )

    return StockBalance.objects.select_for_update().get(pk=balance.pk)


def record_stock_movement(
    *,
    item,
    branch,
    movement_type,
    quantity,
    reference_number="",
    notes="",
    created_by=None,
    transaction_id=None,
):
    transaction_id = transaction_id or uuid.uuid4()

    with transaction.atomic():
        balance = _locked_stock_balance(item, branch)

        if movement_type == StockMovement.MovementType.OPENING:
            if (
                balance.quantity != 0
                or StockMovement.objects.filter(
                    item=item,
                    branch=branch,
                ).exists()
            ):
                raise ValidationError(
                    "Opening stock has already been recorded."
                )

        positive_movements = {
            StockMovement.MovementType.OPENING,
            StockMovement.MovementType.PURCHASE,
            StockMovement.MovementType.SALE_RETURN,
            StockMovement.MovementType.ADJUSTMENT_IN,
        }
        negative_movements = {
            StockMovement.MovementType.SALE,
            StockMovement.MovementType.PURCHASE_RETURN,
            StockMovement.MovementType.ADJUSTMENT_OUT,
        }

        if movement_type in positive_movements:
            stock_before = balance.quantity
            stock_after = stock_before + quantity
        elif movement_type in negative_movements:
            if balance.available_quantity < quantity:
                raise ValidationError("Insufficient available stock.")

            stock_before = balance.quantity
            stock_after = stock_before - quantity
        else:
            raise ValidationError("Unsupported stock movement type.")

        balance.quantity = stock_after
        balance.save(update_fields=["quantity", "updated_at"])

        movement = StockMovement.objects.create(
            transaction_id=transaction_id,
            item=item,
            branch=branch,
            movement_type=movement_type,
            quantity=quantity,
            stock_before=stock_before,
            stock_after=stock_after,
            reference_number=reference_number,
            notes=notes,
            created_by=created_by,
        )

    return movement, stock_before, stock_after
