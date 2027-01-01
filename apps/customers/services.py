import re

from django.db import transaction

from apps.customers.models import Customer, CustomerCodeSequence

CODE_PATTERN = re.compile(r"^CUST-(\d+)$")


def allocate_customer_code(business):
    with transaction.atomic():
        sequence, created = CustomerCodeSequence.objects.get_or_create(business=business, defaults={"next_number": 1})
        sequence = CustomerCodeSequence.objects.select_for_update().get(pk=sequence.pk)
        if created:
            largest = 0
            for code in Customer.objects.filter(business=business).values_list("customer_code", flat=True):
                match = CODE_PATTERN.fullmatch(code or "")
                if match:
                    largest = max(largest, int(match.group(1)))
            sequence.next_number = max(sequence.next_number, largest + 1)
        while True:
            code = f"CUST-{sequence.next_number:06d}"
            sequence.next_number += 1
            if not Customer.objects.filter(business=business, customer_code=code).exists():
                sequence.save(update_fields=["next_number"])
                return code
