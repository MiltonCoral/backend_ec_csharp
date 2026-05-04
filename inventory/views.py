import csv
import io

from django.http import HttpResponse
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from core.mixins import CompanyModelViewSet
from core.permissions import IsAuthenticatedCompanyUser, IsCompanyAdmin

from .importers import (
    CSV_TEMPLATE_EXAMPLE, CSV_TEMPLATE_HEADERS,
    _parse_csv, _parse_xlsx, validate_and_parse_rows,
)
from .models import Product, Warehouse
from .serializers import ProductSerializer, WarehouseSerializer


class WarehouseViewSet(CompanyModelViewSet):
    queryset = Warehouse.objects.all()
    serializer_class = WarehouseSerializer
    permission_classes = [IsAuthenticatedCompanyUser]


class ProductViewSet(CompanyModelViewSet):
    queryset = Product.objects.select_related('warehouse')
    serializer_class = ProductSerializer
    permission_classes = [IsAuthenticatedCompanyUser]

    def get_queryset(self):
        qs = super().get_queryset().filter(is_active=True)
        if supplier_id := self.request.query_params.get('supplier_id'):
            qs = qs.filter(supplier_id=supplier_id)
        return qs

    def perform_create(self, serializer):
        product = serializer.save(company=self.request.user.company)
        from core.audit import log_action
        log_action(self.request.user, 'product.created', product)

    def perform_update(self, serializer):
        product = serializer.save()
        from core.audit import log_action
        log_action(self.request.user, 'product.updated', product)

    def destroy(self, request, *args, **kwargs):
        product = self.get_object()
        if product.invoiceline_set.exists():
            raise ValidationError(
                'This product cannot be deleted because it has been '
                'used in one or more invoices. '
                'Deactivate it instead.'
            )
        product.is_active = False
        product.save(update_fields=['is_active'])
        return Response(status=status.HTTP_204_NO_CONTENT)

    # ── Import ────────────────────────────────────────────────────────────────

    @action(
        detail=False, methods=['post'], url_path='import',
        permission_classes=[IsCompanyAdmin],
    )
    def import_products(self, request):
        file = request.FILES.get('file')
        if not file:
            return Response(
                {'file': ['Este campo es requerido.']},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if file.size > 5 * 1024 * 1024:
            return Response(
                {'file': ['El archivo no puede superar 5MB.']},
                status=status.HTTP_400_BAD_REQUEST,
            )

        content_type = file.content_type or ''
        is_xlsx = 'spreadsheetml' in content_type
        is_csv = 'csv' in content_type or content_type in ('text/plain', 'application/octet-stream')

        if not is_xlsx and not is_csv:
            name = (file.name or '').lower()
            if name.endswith('.xlsx'):
                is_xlsx = True
            elif name.endswith('.csv'):
                is_csv = True
            else:
                return Response(
                    {'file': ['Tipo de archivo no permitido. Use CSV o XLSX.']},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        file_bytes = file.read()

        if is_xlsx and not file_bytes[:4].startswith(b'PK'):
            return Response(
                {'file': ['El contenido del archivo no coincide con su extensión.']},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            if is_xlsx:
                headers, data_rows = _parse_xlsx(file_bytes)
            else:
                headers, data_rows = _parse_csv(file_bytes)
        except Exception as e:
            return Response(
                {'file': [f'Error al leer el archivo: {e}']},
                status=status.HTTP_400_BAD_REQUEST,
            )

        company = request.user.company
        valid_rows, error_rows = validate_and_parse_rows(headers, data_rows, company)
        confirm = request.query_params.get('confirm', '').lower() == 'true'

        if not confirm:
            return Response({
                'valid_rows': len(valid_rows),
                'error_rows': error_rows,
                'preview': valid_rows[:5],
            }, status=status.HTTP_200_OK)

        imported = 0
        for row in valid_rows:
            Product.objects.create(company=company, **row)
            imported += 1

        return Response({
            'imported': imported,
            'skipped': len(error_rows),
            'errors': error_rows,
        }, status=status.HTTP_201_CREATED)

    @action(
        detail=False, methods=['get'], url_path='import/template',
        permission_classes=[IsCompanyAdmin],
    )
    def import_template(self, request):
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(CSV_TEMPLATE_HEADERS)
        writer.writerow(CSV_TEMPLATE_EXAMPLE)
        response = HttpResponse(output.getvalue(), content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="plantilla_productos.csv"'
        return response
