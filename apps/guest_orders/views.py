import secrets
import hashlib
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from rest_framework import permissions, generics
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework import status
from rest_framework.views import APIView

from .models import GuestOrderPayment, GuestOrder
from .serializers import GuestOrderTrackingSerializer, StaffGuestOrderSerializer
from .services import create_guest_order, transition_order, verify_payment
from apps.businesses.models import BusinessMembership
from .permissions import can_access_payment_proof


class GuestOrderPaymentProofView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, payment_id):
        payment = GuestOrderPayment.objects.select_related("order").filter(
            pk=payment_id,
        ).first()
        if payment is None or not can_access_payment_proof(request.user, payment):
            raise Http404
        if not payment.proof_file:
            raise Http404
        try:
            if not payment.proof_file.storage.exists(payment.proof_file.name):
                raise Http404
            proof = payment.proof_file.open("rb")
        except (FileNotFoundError, OSError):
            raise Http404
        return FileResponse(
            proof,
            content_type="application/octet-stream",
            as_attachment=True,
            filename="payment-proof",
        )

class GuestOrderPaymentProofUploadView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]
    max_size = 5 * 1024 * 1024

    def post(self, request, order_id, payment_id):
        payment = GuestOrderPayment.objects.select_related("order").filter(pk=payment_id, order_id=order_id).first()
        if payment is None or not can_access_payment_proof(request.user, payment):
            raise Http404
        if payment.payment_method != GuestOrderPayment.PaymentMethod.BANK_TRANSFER:
            raise ValidationError({"payment": "Proofs are only accepted for bank-transfer payments."})
        upload = request.FILES.get("proof_file")
        if not upload:
            raise ValidationError({"proof_file": "A JPEG, PNG or PDF proof file is required."})
        if upload.size > self.max_size:
            raise ValidationError({"proof_file": "The proof file must not exceed 5 MB."})
        head = upload.read(16)
        upload.seek(0)
        # The file signature is authoritative; the client MIME type is not.
        valid = head.startswith(b"\xff\xd8\xff") or head.startswith(b"\x89PNG\r\n\x1a\n") or head.startswith(b"%PDF-")
        if not valid:
            raise ValidationError({"proof_file": "The file content must be a valid JPEG, PNG or PDF."})
        with transaction.atomic():
            locked = GuestOrderPayment.objects.select_for_update().select_related("order").get(pk=payment.id)
            old_name = locked.proof_file.name if locked.proof_file else ""
            locked.proof_file = upload
            locked.proof_sha256 = hashlib.sha256(upload.read()).hexdigest()
            upload.seek(0)
            locked.payment_status = GuestOrderPayment.PaymentStatus.UNDER_REVIEW
            locked.order.payment_status = GuestOrder.PaymentStatus.PROOF_SUBMITTED
            locked.save(update_fields=["proof_file", "proof_sha256", "payment_status", "updated_at"])
            locked.order.save(update_fields=["payment_status", "updated_at"])
            new_name = locked.proof_file.name
            if old_name and old_name != new_name:
                locked.proof_file.storage.delete(old_name)
        return Response({"payment_id": str(payment.id), "payment_status": locked.payment_status}, status=status.HTTP_200_OK)

class PublicGuestOrderCreateView(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    def post(self, request, slug):
        storefront = get_object_or_404(GuestOrder._meta.get_field("storefront").remote_field.model.objects.select_related("business", "fulfillment_branch"), public_slug=slug, is_enabled=True, business__is_active=True, fulfillment_branch__is_active=True)
        order, token, duplicate = create_guest_order(storefront=storefront, payload=request.data, idempotency_key=request.headers.get("Idempotency-Key", ""))
        data = {"order_number": order.order_number, "order_status": order.order_status, "payment_status": order.payment_status, "total": order.total, "currency_code": order.currency_code, "duplicate": duplicate}
        if token: data["tracking_token"] = token
        return Response(data, status=status.HTTP_200_OK if duplicate else status.HTTP_201_CREATED)

class PublicGuestOrderTrackingView(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    def get(self, request):
        order = GuestOrder.objects.prefetch_related("items").filter(order_number=request.query_params.get("order_number", "")).first()
        token = request.query_params.get("tracking_token", "")
        if not order or not token or not secrets.compare_digest(order.tracking_secret_hash, GuestOrder.hash_lookup(token)):
            return Response({"detail": "Invalid tracking credentials."}, status=status.HTTP_404_NOT_FOUND)
        return Response(GuestOrderTrackingSerializer(order).data)

class StaffGuestOrderListView(generics.ListAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = StaffGuestOrderSerializer
    def get_queryset(self):
        businesses = BusinessMembership.objects.filter(user=self.request.user, status=BusinessMembership.Status.ACTIVE).values("business_id")
        return GuestOrder.objects.filter(business_id__in=businesses).prefetch_related("items").order_by("-created_at")

class StaffGuestOrderDetailView(generics.RetrieveAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = StaffGuestOrderSerializer
    lookup_url_kwarg = "order_id"
    def get_queryset(self):
        businesses = BusinessMembership.objects.filter(user=self.request.user, status=BusinessMembership.Status.ACTIVE).values("business_id")
        return GuestOrder.objects.filter(business_id__in=businesses).prefetch_related("items")

class StaffGuestOrderStatusView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    def post(self, request, order_id):
        try: order = transition_order(order_id=order_id, user=request.user, new_status=request.data.get("status"))
        except GuestOrder.DoesNotExist: raise Http404
        return Response(StaffGuestOrderSerializer(order).data)

class StaffGuestPaymentVerifyView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    def post(self, request, order_id, payment_id):
        try: payment = verify_payment(payment_id=payment_id, user=request.user)
        except GuestOrderPayment.DoesNotExist: raise Http404
        if payment.order_id != order_id: raise Http404
        return Response({"payment_id": payment.id, "payment_status": payment.payment_status, "order_payment_status": payment.order.payment_status})
