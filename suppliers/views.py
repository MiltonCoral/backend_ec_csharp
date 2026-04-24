from rest_framework.mixins import (
    CreateModelMixin, ListModelMixin,
    RetrieveModelMixin, UpdateModelMixin,
)
from rest_framework.viewsets import GenericViewSet

from core.mixins import CompanyModelViewSet
from core.permissions import IsAuthenticatedCompanyUser, IsCompanyAdmin

from .models import Supplier
from .serializers import SupplierSerializer


class SupplierViewSet(
    ListModelMixin, RetrieveModelMixin,
    CreateModelMixin, UpdateModelMixin,
    GenericViewSet,
):
    queryset = Supplier.objects.all()
    serializer_class = SupplierSerializer

    def get_queryset(self):
        return super().get_queryset().filter(company=self.request.user.company)

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update'):
            return [IsCompanyAdmin()]
        return [IsAuthenticatedCompanyUser()]

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)
