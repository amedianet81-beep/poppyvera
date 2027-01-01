from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from apps.branches.models import Branch
from apps.customers.models import Customer
from apps.inventory.models import Item

from .models import (
    Sale,
    SaleItem,
    SalePayment,
    CustomerPaymentAllocation,
    CustomerPaymentReceipt,
)
from .services import (
    build_credit_recovery_request_hash,
    create_credit_recovery,
    create_sale,
    customer_credit_outstanding,
    sale_remaining_outstanding,
)


class SaleItemInputSerializer(serializers.Serializer):
    item = serializers.PrimaryKeyRelatedField(queryset=Item.objects.all())
    quantity = serializers.DecimalField(
        max_digits=14,
        decimal_places=3,
        min_value=Decimal("0.001"),
    )
    unit_selling_price = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        required=False,
        min_value=Decimal("0"),
    )
    discount_amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        required=False,
        default=Decimal("0"),
        min_value=Decimal("0"),
    )


class SalePaymentInputSerializer(serializers.Serializer):
    payment_method = serializers.ChoiceField(
        choices=SalePayment.PaymentMethod.choices,
    )
    amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.01"),
        required=False,
    )
    paid_amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.01"),
        required=False,
        write_only=True,
    )
    reference_number = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        default="",
    )
    amount_received = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0"),
        required=False,
        allow_null=True,
    )
    change_given = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0"),
        required=False,
        default=Decimal("0"),
    )
    card_brand = serializers.ChoiceField(
        choices=SalePayment.CardBrand.choices,
        required=False,
        allow_blank=True,
        default="",
    )
    card_last_four = serializers.CharField(
        max_length=4,
        required=False,
        allow_blank=True,
        default="",
    )
    transaction_reference = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        default="",
    )
    terminal_slip_number = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        default="",
    )

    def validate(self, attrs):
        amount = attrs.get("amount")
        paid_amount = attrs.get("paid_amount")
        if amount is None and paid_amount is None:
            raise serializers.ValidationError({
                "amount": "A payment amount is required."
            })
        if amount is not None and paid_amount is not None:
            if amount != paid_amount:
                raise serializers.ValidationError({
                    "paid_amount": "Amount and paid_amount must match."
                })

        attrs["amount"] = paid_amount if amount is None else amount
        attrs.pop("paid_amount", None)

        method = attrs["payment_method"]
        amount = attrs["amount"]

        if method == SalePayment.PaymentMethod.CASH:
            amount_received = attrs.get("amount_received")
            change_given = attrs["change_given"]
            if amount_received is None:
                attrs["amount_received"] = amount
                attrs["change_given"] = Decimal("0")
            elif amount_received < amount:
                raise serializers.ValidationError({
                    "amount_received": (
                        "Amount received cannot be less than the paid amount."
                    )
                })
            elif amount_received - amount != change_given:
                raise serializers.ValidationError({
                    "change_given": (
                        "Change must equal amount received minus paid amount."
                    )
                })

        if method == SalePayment.PaymentMethod.CARD:
            card_brand = attrs.get("card_brand", "")
            card_last_four = attrs.get("card_last_four", "")
            if not card_brand:
                raise serializers.ValidationError({
                    "card_brand": "Card brand is required."
                })
            if (
                len(card_last_four) != 4
                or not card_last_four.isdigit()
            ):
                raise serializers.ValidationError({
                    "card_last_four": (
                        "Card last four digits must contain exactly four digits."
                    )
                })

        if method != SalePayment.PaymentMethod.CASH:
            attrs["amount_received"] = None
            attrs["change_given"] = Decimal("0")

        if method != SalePayment.PaymentMethod.CARD:
            attrs["card_brand"] = ""
            attrs["card_last_four"] = ""
            attrs["transaction_reference"] = ""
            attrs["terminal_slip_number"] = ""

        if method == SalePayment.PaymentMethod.CREDIT:
            attrs["credit_outstanding"] = amount
        else:
            attrs["credit_outstanding"] = Decimal("0")

        return attrs


class CustomerPaymentAllocationInputSerializer(serializers.Serializer):
    sale = serializers.PrimaryKeyRelatedField(queryset=Sale.objects.all())
    amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.01"),
    )


class CustomerPaymentReceiptCreateSerializer(serializers.Serializer):
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.all())
    customer = serializers.PrimaryKeyRelatedField(
        queryset=Customer.objects.all(),
    )
    idempotency_key = serializers.CharField(max_length=100)
    payment_method = serializers.ChoiceField(
        choices=CustomerPaymentReceipt.PaymentMethod.choices,
    )
    amount = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0.01"),
    )
    amount_received = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0"),
        required=False,
        allow_null=True,
    )
    change_given = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        min_value=Decimal("0"),
        required=False,
        default=Decimal("0"),
    )
    card_brand = serializers.ChoiceField(
        choices=CustomerPaymentReceipt.CardBrand.choices,
        required=False,
        allow_blank=True,
        default="",
    )
    card_last_four = serializers.CharField(
        max_length=4,
        required=False,
        allow_blank=True,
        default="",
    )
    bank_name = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        default="",
    )
    transfer_reference = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        default="",
    )
    allocations = CustomerPaymentAllocationInputSerializer(many=True)

    def validate(self, attrs):
        view = self.context["view"]
        business = view.get_business()
        branch = attrs["branch"]
        customer = attrs["customer"]

        if branch.business_id != business.id or not branch.is_active:
            raise serializers.ValidationError({
                "branch": "Invalid or inactive branch."
            })
        view.check_branch_access(branch)

        if customer.business_id != business.id:
            raise serializers.ValidationError({
                "customer": "Customer belongs to another business."
            })

        allocations = attrs["allocations"]
        if not allocations:
            raise serializers.ValidationError({
                "allocations": "At least one invoice allocation is required."
            })

        sale_ids = [allocation["sale"].id for allocation in allocations]
        if len(sale_ids) != len(set(sale_ids)):
            raise serializers.ValidationError({
                "allocations": "An invoice can only be allocated once."
            })

        permitted_branch_ids = set(
            view.get_permitted_branches().values_list("id", flat=True)
        )
        allocation_total = Decimal("0")
        for allocation in allocations:
            sale = allocation["sale"]
            if (
                sale.business_id != business.id
                or sale.customer_id != customer.id
                or sale.status != Sale.Status.COMPLETED
            ):
                raise serializers.ValidationError({
                    "allocations": (
                        "An invoice does not belong to this customer and business."
                    )
                })
            if sale.branch_id not in permitted_branch_ids:
                view.check_branch_access(sale.branch)

            remaining = sale_remaining_outstanding(sale)
            if allocation["amount"] > remaining:
                raise serializers.ValidationError({
                    "allocations": (
                        "An allocation exceeds the invoice's remaining balance."
                    )
                })
            allocation_total += allocation["amount"]

        amount = attrs["amount"]
        if allocation_total != amount:
            raise serializers.ValidationError({
                "allocations": (
                    "Allocation total must equal the receipt amount."
                )
            })

        method = attrs["payment_method"]
        if method == CustomerPaymentReceipt.PaymentMethod.CASH:
            amount_received = attrs.get("amount_received")
            change_given = attrs["change_given"]
            if amount_received is None:
                attrs["amount_received"] = amount
                attrs["change_given"] = Decimal("0")
            elif amount_received < amount:
                raise serializers.ValidationError({
                    "amount_received": (
                        "Amount received cannot be less than the payment amount."
                    )
                })
            elif amount_received - amount != change_given:
                raise serializers.ValidationError({
                    "change_given": (
                        "Change must equal amount received minus payment amount."
                    )
                })
        else:
            attrs["amount_received"] = None
            attrs["change_given"] = Decimal("0")

        if method == CustomerPaymentReceipt.PaymentMethod.CARD:
            card_brand = attrs.get("card_brand", "")
            card_last_four = attrs.get("card_last_four", "")
            if not card_brand:
                raise serializers.ValidationError({
                    "card_brand": "Card brand is required."
                })
            if (
                len(card_last_four) != 4
                or not card_last_four.isdigit()
            ):
                raise serializers.ValidationError({
                    "card_last_four": (
                        "Card last four digits must contain exactly four digits."
                    )
                })
        else:
            attrs["card_brand"] = ""
            attrs["card_last_four"] = ""

        if method == CustomerPaymentReceipt.PaymentMethod.BANK_TRANSFER:
            if not attrs.get("bank_name"):
                raise serializers.ValidationError({
                    "bank_name": "Bank name is required."
                })
            if not attrs.get("transfer_reference"):
                raise serializers.ValidationError({
                    "transfer_reference": "Transfer reference is required."
                })
        else:
            attrs["bank_name"] = ""
            attrs["transfer_reference"] = ""

        metadata = {
            "amount_received": attrs.get("amount_received"),
            "change_given": attrs["change_given"],
            "card_brand": attrs.get("card_brand", ""),
            "card_last_four": attrs.get("card_last_four", ""),
            "bank_name": attrs.get("bank_name", ""),
            "transfer_reference": attrs.get("transfer_reference", ""),
        }
        attrs["request_hash"] = build_credit_recovery_request_hash(
            customer_id=customer.id,
            branch_id=branch.id,
            amount=amount,
            payment_method=method,
            metadata=metadata,
            allocations=allocations,
        )
        attrs["permitted_branch_ids"] = permitted_branch_ids
        return attrs

    def create(self, validated_data):
        view = self.context["view"]
        try:
            receipt, created = create_credit_recovery(
                business=view.get_business(),
                branch=validated_data["branch"],
                customer=validated_data["customer"],
                payment_method=validated_data["payment_method"],
                amount=validated_data["amount"],
                metadata={
                    "amount_received": validated_data.get("amount_received"),
                    "change_given": validated_data["change_given"],
                    "card_brand": validated_data.get("card_brand", ""),
                    "card_last_four": validated_data.get("card_last_four", ""),
                    "bank_name": validated_data.get("bank_name", ""),
                    "transfer_reference": validated_data.get(
                        "transfer_reference",
                        "",
                    ),
                },
                allocations=validated_data["allocations"],
                idempotency_key=validated_data["idempotency_key"],
                request_hash=validated_data["request_hash"],
                user=self.context["request"].user,
                permitted_branch_ids=validated_data["permitted_branch_ids"],
                ip_address=self.context["request"].META.get("REMOTE_ADDR"),
            )
        except ValueError as error:
            raise serializers.ValidationError({
                "detail": str(error),
            })

        self.created = created
        return receipt


class SaleCreateSerializer(serializers.Serializer):
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.all())
    customer = serializers.PrimaryKeyRelatedField(
        queryset=Customer.objects.all(),
        required=False,
        allow_null=True,
    )
    sale_date = serializers.DateTimeField(required=False, default=timezone.now)
    items = SaleItemInputSerializer(many=True)
    payments = SalePaymentInputSerializer(many=True)

    def validate(self, attrs):
        view = self.context["view"]
        business = view.get_business()
        branch = attrs["branch"]

        if branch.business_id != business.id or not branch.is_active:
            raise serializers.ValidationError({
                "branch": "Invalid or inactive branch."
            })
        view.check_branch_access(branch)

        customer = attrs.get("customer")
        if customer and customer.business_id != business.id:
            raise serializers.ValidationError({
                "customer": "Customer belongs to another business."
            })

        items = attrs["items"]
        if not items:
            raise serializers.ValidationError({
                "items": "At least one sale item is required."
            })

        validated_items = []
        subtotal = Decimal("0")
        discount_total = Decimal("0")

        for item_input in items:
            item = item_input["item"]
            if item.business_id != business.id or not item.is_active:
                raise serializers.ValidationError({
                    "items": "Selected item is invalid or inactive."
                })

            quantity = item_input["quantity"]
            unit_selling_price = item_input.get(
                "unit_selling_price",
                item.selling_price,
            )
            discount_amount = item_input["discount_amount"]
            gross_amount = quantity * unit_selling_price

            if discount_amount > gross_amount:
                raise serializers.ValidationError({
                    "items": "A line discount cannot exceed its gross amount."
                })

            line_total = gross_amount - discount_amount
            subtotal += gross_amount
            discount_total += discount_amount
            validated_items.append({
                "item": item,
                "quantity": quantity,
                "unit_selling_price": unit_selling_price,
                "discount_amount": discount_amount,
                "gross_amount": gross_amount,
                "line_total": line_total,
            })

        payments = attrs["payments"]
        if not payments:
            raise serializers.ValidationError({
                "payments": "At least one payment is required."
            })

        total = subtotal - discount_total
        payment_total = sum(
            (payment["amount"] for payment in payments),
            start=Decimal("0"),
        )
        if payment_total != total:
            raise serializers.ValidationError({
                "payments": (
                    "Payment total must equal the sale total; "
                    "use CREDIT for any outstanding balance."
                )
            })

        credit_amount = sum(
            (
                payment["amount"]
                for payment in payments
                if payment["payment_method"]
                == SalePayment.PaymentMethod.CREDIT
            ),
            start=Decimal("0"),
        )

        if credit_amount:
            if customer is None:
                raise serializers.ValidationError({
                    "customer": "A customer is required for credit sales."
                })
            if not customer.is_active:
                raise serializers.ValidationError({
                    "customer": "Credit sales require an active customer."
                })

            existing_outstanding = customer_credit_outstanding(customer)
            if (
                existing_outstanding + credit_amount
                > customer.credit_limit
            ):
                raise serializers.ValidationError({
                    "payments": (
                        "Credit amount exceeds the customer's credit limit."
                    )
                })

        attrs["validated_items"] = validated_items
        attrs["validated_payments"] = payments
        return attrs

    def create(self, validated_data):
        view = self.context["view"]
        return create_sale(
            business=view.get_business(),
            branch=validated_data["branch"],
            customer=validated_data.get("customer"),
            items=validated_data["validated_items"],
            payments=validated_data["validated_payments"],
            sale_date=validated_data["sale_date"],
            user=self.context["request"].user,
            ip_address=self.context["request"].META.get("REMOTE_ADDR"),
        )


class SaleItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = SaleItem
        fields = [
            "id",
            "item",
            "item_name",
            "quantity",
            "unit_selling_price",
            "discount_amount",
            "line_total",
            "created_at",
        ]
        read_only_fields = fields


class SalePaymentSerializer(serializers.ModelSerializer):
    paid_amount = serializers.DecimalField(
        source="amount",
        max_digits=14,
        decimal_places=2,
        read_only=True,
    )

    class Meta:
        model = SalePayment
        fields = [
            "id",
            "payment_method",
            "amount",
            "paid_amount",
            "reference_number",
            "amount_received",
            "change_given",
            "card_brand",
            "card_last_four",
            "transaction_reference",
            "terminal_slip_number",
            "credit_outstanding",
            "created_at",
        ]
        read_only_fields = fields


class CustomerPaymentAllocationSerializer(serializers.ModelSerializer):
    sale_invoice_number = serializers.CharField(
        source="sale.invoice_number",
        read_only=True,
    )

    class Meta:
        model = CustomerPaymentAllocation
        fields = [
            "id",
            "sale",
            "sale_invoice_number",
            "amount",
            "created_at",
        ]
        read_only_fields = fields


class CustomerPaymentReceiptSerializer(serializers.ModelSerializer):
    allocations = CustomerPaymentAllocationSerializer(many=True, read_only=True)
    created_by_email = serializers.CharField(
        source="created_by.email",
        read_only=True,
        default=None,
    )

    class Meta:
        model = CustomerPaymentReceipt
        fields = [
            "id",
            "business",
            "branch",
            "customer",
            "receipt_number",
            "payment_method",
            "amount",
            "received_at",
            "amount_received",
            "change_given",
            "card_brand",
            "card_last_four",
            "bank_name",
            "transfer_reference",
            "created_by",
            "created_by_email",
            "allocations",
            "created_at",
        ]
        read_only_fields = fields


class CustomerCreditInvoiceSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    original_outstanding = serializers.DecimalField(
        source="outstanding_balance",
        max_digits=14,
        decimal_places=2,
        read_only=True,
    )
    recovered = serializers.SerializerMethodField()
    remaining = serializers.SerializerMethodField()

    class Meta:
        model = Sale
        fields = [
            "id",
            "invoice_number",
            "sale_date",
            "branch",
            "branch_name",
            "original_outstanding",
            "recovered",
            "remaining",
        ]
        read_only_fields = fields

    def get_recovered(self, sale):
        remaining = sale_remaining_outstanding(sale)
        return sale.outstanding_balance - remaining

    def get_remaining(self, sale):
        return sale_remaining_outstanding(sale)


class CustomerOutstandingSerializer(serializers.ModelSerializer):
    outstanding = serializers.SerializerMethodField()
    invoice_count = serializers.SerializerMethodField()

    class Meta:
        model = Customer
        fields = [
            "id",
            "customer_code",
            "name",
            "phone_number",
            "email",
            "credit_limit",
            "is_active",
            "outstanding",
            "invoice_count",
        ]
        read_only_fields = fields

    def _credit_sales(self, customer):
        view = self.context["view"]
        return Sale.objects.filter(
            customer=customer,
            status=Sale.Status.COMPLETED,
            branch__in=view.get_permitted_branches(),
        )

    def get_outstanding(self, customer):
        return sum(
            (
                sale_remaining_outstanding(sale)
                for sale in self._credit_sales(customer)
            ),
            start=Decimal("0"),
        )

    def get_invoice_count(self, customer):
        return sum(
            (
                1
                for sale in self._credit_sales(customer)
                if sale_remaining_outstanding(sale) > 0
            ),
            start=0,
        )


class CustomerCreditDetailSerializer(CustomerOutstandingSerializer):
    invoices = serializers.SerializerMethodField()

    class Meta(CustomerOutstandingSerializer.Meta):
        fields = [
            *CustomerOutstandingSerializer.Meta.fields,
            "invoices",
        ]

    def get_invoices(self, customer):
        sales = self._credit_sales(customer).filter(
            outstanding_balance__gt=0,
        ).order_by("-sale_date")
        invoices = [
            sale
            for sale in sales
            if sale_remaining_outstanding(sale) > 0
        ]
        return CustomerCreditInvoiceSerializer(
            invoices,
            many=True,
            context=self.context,
        ).data


class SaleSerializer(serializers.ModelSerializer):
    items = SaleItemSerializer(many=True, read_only=True)
    payments = SalePaymentSerializer(many=True, read_only=True)
    created_by_email = serializers.CharField(
        source="created_by.email",
        read_only=True,
        default=None,
    )

    class Meta:
        model = Sale
        fields = [
            "id",
            "business",
            "branch",
            "customer",
            "invoice_number",
            "status",
            "sale_date",
            "subtotal",
            "discount_total",
            "total",
            "paid_total",
            "outstanding_balance",
            "created_by",
            "created_by_email",
            "items",
            "payments",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields
