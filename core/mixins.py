from rest_framework.viewsets import ModelViewSet


class CompanyModelViewSet(ModelViewSet):
    """Base viewset that scopes all querysets to request.user.company."""

    def get_queryset(self):
        return super().get_queryset().filter(company=self.request.user.company)

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)
