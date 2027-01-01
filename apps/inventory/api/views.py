
import uuid

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404

from rest_framework import generics, permissions, status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.businesses.models import Business, BusinessMembership
from apps.branches.permissions import permitted_active_branches
from apps.inventory.models import (
    ItemCategory,
    UnitOfMeasure,
    Item,
    ItemCodeReservation,
    StockBalance,
    StockMovement,
)

from .serializers import (
    ItemCategorySerializer,
    UnitOfMeasureSerializer,
    ItemSerializer,
    StockTransactionRequestSerializer,    StockBalanceSerializer,
    StockMovementSerializer,
)
from apps.inventory.services import (
    allocate_item_code,
    record_stock_movement,
)


def _raise_item_integrity_error(error):
    message = str(error).lower()
    if "barcode" in message or "unique_item_barcode_per_business" in message:
        raise ValidationError({
            "barcode": "An item with this barcode already exists for this business."
        })
    if "item_code" in message or "unique_item_code_per_business" in message:
        raise ValidationError({
            "item_code": "An item with this code already exists for this business."
        })
    raise error
class InventoryBusinessAccessMixin:
    permission_classes = [permissions.IsAuthenticated]

    def get_business(self):
        business = get_object_or_404(
            Business,
            pk=self.kwargs["business_id"],
            memberships__user=self.request.user,
            memberships__status=BusinessMembership.Status.ACTIVE,
        )
        return business

    def get_membership(self):
        return BusinessMembership.objects.get(
            business=self.get_business(),
            user=self.request.user,
            status=BusinessMembership.Status.ACTIVE,
        )

    def check_write_permission(self):
        membership = self.get_membership()

        allowed_roles = [
            BusinessMembership.Role.OWNER,
            BusinessMembership.Role.ADMIN,
            BusinessMembership.Role.MANAGER,
        ]

        if membership.role not in allowed_roles:
            raise PermissionDenied(
                "You do not have permission to manage inventory records."
            )

        return membership

    def get_permitted_branches(self):
        return permitted_active_branches(
            self.get_business(),
            self.get_membership(),
        )

    def check_branch_access(self, branch):
        if not self.get_permitted_branches().filter(pk=branch.pk).exists():
            raise PermissionDenied(
                "You do not have permission to access this branch."
            )

    def perform_create(self, serializer):
        membership = self.check_write_permission()
        serializer.save(business=membership.business)

    def perform_update(self, serializer):
        self.check_write_permission()
        serializer.save()


class ItemCategoryListCreateView(
    InventoryBusinessAccessMixin,
    generics.ListCreateAPIView,
):
    serializer_class = ItemCategorySerializer

    def get_queryset(self):
        return ItemCategory.objects.filter(
            business=self.get_business()
        ).order_by("name")


class ItemCategoryDetailView(
    InventoryBusinessAccessMixin,
    generics.RetrieveUpdateDestroyAPIView,
):
    serializer_class = ItemCategorySerializer
    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        return ItemCategory.objects.filter(
            business=self.get_business()
        )


class UnitOfMeasureListCreateView(
    InventoryBusinessAccessMixin,
    generics.ListCreateAPIView,
):
    serializer_class = UnitOfMeasureSerializer

    def get_queryset(self):
        return UnitOfMeasure.objects.filter(
            business=self.get_business()
        ).order_by("name")


class UnitOfMeasureDetailView(
    InventoryBusinessAccessMixin,
    generics.RetrieveUpdateDestroyAPIView,
):
    serializer_class = UnitOfMeasureSerializer
    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        return UnitOfMeasure.objects.filter(
            business=self.get_business()
        )


class ItemListCreateView(
    InventoryBusinessAccessMixin,
    generics.ListCreateAPIView,
):
    serializer_class = ItemSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        business = self.get_business()
        return Item.objects.filter(
            business=business
        ).select_related("category", "unit")

    def perform_create(self, serializer):
        self.check_write_permission()
        try:
            serializer.save(business=self.get_membership().business)
        except IntegrityError as error:
            _raise_item_integrity_error(error)


class ItemCodeReservationView(
    InventoryBusinessAccessMixin,
    APIView,
):
    def post(self, request, business_id):
        business = self.get_business()
        self.check_write_permission()
        with transaction.atomic():
            code = allocate_item_code(business)
            reservation = ItemCodeReservation.objects.create(
                business=business,
                code=code,
            )
        return Response(
            {
                "reservation_id": str(reservation.id),
                "item_code": reservation.code,
            },
            status=status.HTTP_201_CREATED,
        )


class ItemDetailView(
    InventoryBusinessAccessMixin,
    generics.RetrieveUpdateAPIView,
):
    serializer_class = ItemSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        business = self.get_business()
        return Item.objects.filter(
            business=business
        ).select_related("category", "unit")

    def perform_update(self, serializer):
        self.check_write_permission()
        try:
            serializer.save()
        except IntegrityError as error:
            _raise_item_integrity_error(error)
    

class StockBalanceListView(InventoryBusinessAccessMixin, generics.ListAPIView):
    serializer_class = StockBalanceSerializer

    def get_queryset(self):
        business = self.get_business()

        queryset = StockBalance.objects.filter(
            item__business=business,
            branch__business=business,
            branch__in=self.get_permitted_branches(),
        ).select_related("item", "branch").order_by(
            "branch__name", "item__name"
        )

        branch_id = self.request.query_params.get("branch")
        item_id = self.request.query_params.get("item")

        if branch_id:
            permitted_branch = get_object_or_404(
                self.get_permitted_branches(),
                pk=branch_id,
            )
            queryset = queryset.filter(branch=permitted_branch)

        if item_id:
            queryset = queryset.filter(item_id=item_id)

        return queryset


class StockMovementListView(InventoryBusinessAccessMixin, generics.ListAPIView):
    serializer_class = StockMovementSerializer

    def get_queryset(self):
        business = self.get_business()

        queryset = StockMovement.objects.filter(
            item__business=business,
            branch__business=business,
            branch__in=self.get_permitted_branches(),
        ).select_related(
            "item", "branch", "created_by"
        ).order_by("-created_at")

        branch_id = self.request.query_params.get("branch")
        item_id = self.request.query_params.get("item")

        if branch_id:
            permitted_branch = get_object_or_404(
                self.get_permitted_branches(),
                pk=branch_id,
            )
            queryset = queryset.filter(branch=permitted_branch)

        if item_id:
            queryset = queryset.filter(item_id=item_id)

        return queryset


class StockTransactionView(InventoryBusinessAccessMixin, APIView):

    def get_locked_transfer_balances(self, item, source, destination):
        branches = sorted(
            [source, destination],
            key=lambda branch: str(branch.id),
        )

        for branch in branches:
            StockBalance.objects.get_or_create(
                item=item,
                branch=branch,
                defaults={
                    "quantity": 0,
                    "reserved_quantity": 0,
                },
            )

        balances = StockBalance.objects.select_for_update().filter(
            item=item,
            branch__in=branches,
        ).order_by("branch_id")

        result = {
            balance.branch_id: balance
            for balance in balances
        }

        if len(result) != 2:
            raise ValidationError("Unable to lock both branch stock balances.")

        return result

    def post(self, request, business_id):

        self.check_write_permission()

        serializer = StockTransactionRequestSerializer(
            data=request.data,
            context={"view": self},
        )
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data

        item = data["item"]
        branch = data["branch"]
        movement_type = data["movement_type"]
        quantity = data["quantity"]

        transaction_id = uuid.uuid4()

       
        with transaction.atomic():

            # Handle branch transfer first.
            # Lock both branches in a consistent order.
            if movement_type == "TRANSFER":

                destination = data["destination_branch"]

                balances = self.get_locked_transfer_balances(
                    item,
                    branch,
                    destination,
                )

                source_balance = balances[branch.id]
                destination_balance = balances[destination.id]

                if source_balance.available_quantity < quantity:
                    raise ValidationError(
                        "Insufficient available stock for transfer."
                    )

                source_before = source_balance.quantity
                source_after = source_before - quantity

                destination_before = destination_balance.quantity
                destination_after = destination_before + quantity

                source_balance.quantity = source_after
                destination_balance.quantity = destination_after

                source_balance.save(
                    update_fields=["quantity", "updated_at"]
                )

                destination_balance.save(
                    update_fields=["quantity", "updated_at"]
                )

                StockMovement.objects.create(
                    transaction_id=transaction_id,
                    item=item,
                    branch=branch,
                    movement_type=StockMovement.MovementType.TRANSFER_OUT,
                    quantity=quantity,
                    stock_before=source_before,
                    stock_after=source_after,
                    reference_number=data.get("reference_number", ""),
                    notes=data.get("notes", ""),
                    created_by=request.user,
                )

                StockMovement.objects.create(
                    transaction_id=transaction_id,
                    item=item,
                    branch=destination,
                    movement_type=StockMovement.MovementType.TRANSFER_IN,
                    quantity=quantity,
                    stock_before=destination_before,
                    stock_after=destination_after,
                    reference_number=data.get("reference_number", ""),
                    notes=data.get("notes", ""),
                    created_by=request.user,
                )

                return Response(
                    {
                        "message": "Stock transfer completed successfully.",
                        "transaction_id": str(transaction_id),
                        "source_branch": str(branch.id),
                        "destination_branch": str(destination.id),
                        "quantity": str(quantity),
                        "source_stock": str(source_after),
                        "destination_stock": str(destination_after),
                    },
                    status=status.HTTP_201_CREATED,
                )

            movement, stock_before, stock_after = record_stock_movement(
                item=item,
                branch=branch,
                movement_type=movement_type,
                quantity=quantity,
                reference_number=data.get("reference_number", ""),
                notes=data.get("notes", ""),
                created_by=request.user,
                transaction_id=transaction_id,
            )

        return Response(
            {
                "message": "Stock transaction completed successfully.",
                "transaction_id": str(transaction_id),
                "movement_id": str(movement.id),
                "item": str(item.id),
                "branch": str(branch.id),
                "movement_type": movement_type,
                "quantity": str(quantity),
                "stock_before": str(stock_before),
                "stock_after": str(stock_after),
            },
            status=status.HTTP_201_CREATED,
        )

