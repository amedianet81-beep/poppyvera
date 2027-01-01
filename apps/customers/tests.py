from decimal import Decimal

from django.urls import reverse
from rest_framework.test import APIClient, APITestCase

from apps.accounts.models import User
from apps.businesses.models import Business, BusinessMembership

from .models import Customer


class CustomerApiTests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(email="owner@example.com", password="Password123!")
        self.viewer = User.objects.create_user(email="viewer@example.com", password="Password123!")
        self.cashier = User.objects.create_user(email="cashier@example.com", password="Password123!")
        self.business = Business.objects.create(name="Primary")
        self.other_business = Business.objects.create(name="Other")
        for user, role in [(self.owner, "owner"), (self.viewer, "viewer"), (self.cashier, "cashier")]:
            BusinessMembership.objects.create(business=self.business, user=user, role=role, status="active")
        BusinessMembership.objects.create(business=self.other_business, user=self.owner, role="owner", status="active")
        self.url = reverse("customer-list", kwargs={"business_id": self.business.id})
        self.client = APIClient()

    def authenticate(self, user):
        self.client.force_authenticate(user=user)

    def test_code_is_generated_and_supplied_code_is_ignored(self):
        self.authenticate(self.owner)
        response = self.client.post(self.url, {"customer_code": "EVIL-1", "name": "Alice", "credit_limit": "100.00"}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["customer_code"], "CUST-000001")
        response = self.client.post(self.url, {"customer_code": "CUST-000001", "name": "Bob"}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["customer_code"], "CUST-000002")

    def test_business_isolation(self):
        self.authenticate(self.owner)
        foreign = Customer.objects.create(business=self.other_business, customer_code="CUST-000001", name="Foreign")
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(str(foreign.id), {row["id"] for row in response.data})
        self.assertEqual(self.client.get(reverse("customer-detail", kwargs={"business_id": self.business.id, "pk": foreign.id})).status_code, 404)

    def test_viewer_and_cashier_are_read_only(self):
        for user in [self.viewer, self.cashier]:
            self.authenticate(user)
            self.assertEqual(self.client.post(self.url, {"name": "Blocked"}, format="json").status_code, 403)
        self.authenticate(self.owner)
        customer = self.client.post(self.url, {"name": "Readable"}, format="json").data
        self.authenticate(self.viewer)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(self.client.patch(reverse("customer-detail", kwargs={"business_id": self.business.id, "pk": customer["id"]}), {"name": "Blocked"}, format="json").status_code, 403)

    def test_search_active_filter_and_negative_credit_limit(self):
        self.authenticate(self.owner)
        self.client.post(self.url, {"name": "Active Alice", "phone_number": "0771234567", "credit_limit": "250"}, format="json")
        self.client.post(self.url, {"name": "Inactive Bob", "is_active": False}, format="json")
        self.assertEqual(len(self.client.get(self.url, {"search": "077123"}).data), 1)
        self.assertEqual(len(self.client.get(self.url, {"is_active": "false"}).data), 1)
        response = self.client.post(self.url, {"name": "Invalid", "credit_limit": "-1"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Customer.objects.filter(name="Invalid").count(), 0)
