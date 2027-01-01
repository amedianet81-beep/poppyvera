
from rest_framework import generics, permissions

from apps.businesses.models import Business
from .serializers import BusinessRegistrationSerializer


class BusinessRegistrationView(generics.CreateAPIView):
    queryset = Business.objects.all()
    serializer_class = BusinessRegistrationSerializer
    permission_classes = [permissions.IsAuthenticated]
