from django.db.models import Q

from core.mixins import CompanyModelViewSet
from core.permissions import IsAuthenticatedCompanyUser

from .models import Client
from .serializers import ClientSerializer


class ClientViewSet(CompanyModelViewSet):
    queryset = Client.objects.all()
    serializer_class = ClientSerializer
    permission_classes = [IsAuthenticatedCompanyUser]

    def get_queryset(self):
        qs = super().get_queryset()
        search = self.request.query_params.get('search')
        if search:
            qs = qs.filter(
                Q(name__icontains=search) | Q(identifier_number__icontains=search)
            )
        return qs

    def perform_create(self, serializer):
        client = serializer.save(company=self.request.user.company)
        from core.audit import log_action
        log_action(self.request.user, 'client.created', client)

    def perform_update(self, serializer):
        client = serializer.save()
        from core.audit import log_action
        log_action(self.request.user, 'client.updated', client)
