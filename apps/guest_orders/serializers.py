from rest_framework import serializers
from .models import GuestOrder

class GuestOrderTrackingSerializer(serializers.ModelSerializer):
    items = serializers.SerializerMethodField()
    class Meta:
        model = GuestOrder
        fields = ["order_number", "order_status", "payment_status", "total", "currency_code", "created_at", "items"]
    def get_items(self, obj):
        return [{"name": x.item_name, "quantity": x.quantity, "unit_price": x.unit_price, "line_total": x.line_total} for x in obj.items.all()]

class StaffGuestOrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = GuestOrder
        fields = ["id", "order_number", "customer_name", "customer_phone", "delivery_address", "order_note", "subtotal", "delivery_fee", "total", "order_status", "payment_status", "currency_code", "expires_at", "created_at"]
