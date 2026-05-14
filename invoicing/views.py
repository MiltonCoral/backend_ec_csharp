from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework import serializers as drf_serializers

from accounting.models import Account, JournalEntry, JournalEntryLine
from clients.models import Client
from core.mixins import CompanyModelViewSet
from core.permissions import IsAdminOrStaff, IsAuthenticatedCompanyUser, IsCompanyAdmin
from inventory.models import Product

from .models import Invoice, InvoiceLine
from .serializers import InvoiceListSerializer, InvoiceSerializer
from .services import (
    InvoicePostingError,
    cancel_invoice,
    mark_sri_authorized,
    mark_sri_rejected,
    mark_sri_submitted,
    pay_invoice,
    post_invoice_transaction,
)
from .utils import calculate_invoice_totals, calculate_line


# ── Quick invoice serializers ─────────────────────────────────────────────────

class QuickInvoiceLineSerializer(drf_serializers.Serializer):
    product = drf_serializers.PrimaryKeyRelatedField(queryset=Product.objects.none())
    quantity = drf_serializers.IntegerField(min_value=1)
    unit_price = drf_serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, allow_null=True,
    )
    discount_rate = drf_serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False, default=Decimal('0.00'),
    )

    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get('request')
        if request and request.user and request.user.is_authenticated:
            fields['product'].queryset = Product.objects.filter(company=request.user.company)
        return fields


class QuickInvoiceSerializer(drf_serializers.Serializer):
    client_id = drf_serializers.IntegerField(required=False, allow_null=True)
    is_consumidor_final = drf_serializers.BooleanField(default=False)
    lines = QuickInvoiceLineSerializer(many=True)
    payment_method = drf_serializers.ChoiceField(choices=['cash', 'card', 'transfer'])

    def validate(self, data):
        if not data.get('is_consumidor_final') and not data.get('client_id'):
            raise drf_serializers.ValidationError(
                {'client_id': ['Este campo es requerido.']}
            )
        if not data.get('lines'):
            raise drf_serializers.ValidationError(
                {'lines': ['Al menos una línea es requerida.']}
            )
        return data


# ── ViewSet ───────────────────────────────────────────────────────────────────

class InvoiceViewSet(CompanyModelViewSet):
    queryset = Invoice.objects.prefetch_related('invoiceline_set__product').select_related('client')
    serializer_class = InvoiceSerializer
    permission_classes = [IsAuthenticatedCompanyUser]

    def get_serializer_class(self):
        if self.action == 'list':
            return InvoiceListSerializer
        return InvoiceSerializer

    def get_permissions(self):
        if self.action == 'cancel':
            return [IsCompanyAdmin()]
        if self.action in ('issue', 'quick', 'mark_submitted', 'mark_authorized', 'mark_rejected'):
            return [IsAdminOrStaff()]
        return super().get_permissions()

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        if inv_status := params.get('status'):
            qs = qs.filter(status=inv_status)
        if date_from := params.get('date_from'):
            qs = qs.filter(date__gte=date_from)
        if date_to := params.get('date_to'):
            qs = qs.filter(date__lte=date_to)
        if client_id := params.get('client_id'):
            qs = qs.filter(client_id=client_id)
        return qs

    def perform_create(self, serializer):
        invoice = serializer.save(company=self.request.user.company)
        from core.audit import log_action
        log_action(self.request.user, 'invoice.created', invoice)

    @action(detail=True, methods=['post'])
    def issue(self, request, pk=None):
        invoice = self.get_object()
        try:
            invoice = post_invoice_transaction(invoice.id, user=request.user)
        except InvoicePostingError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(InvoiceSerializer(invoice, context={'request': request}).data)

    @action(detail=True, methods=['post'])
    def pay(self, request, pk=None):
        invoice = self.get_object()
        try:
            invoice = pay_invoice(invoice, user=request.user)
        except InvoicePostingError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(InvoiceSerializer(invoice, context={'request': request}).data)

    @action(detail=True, methods=['post'], permission_classes=[IsCompanyAdmin])
    def cancel(self, request, pk=None):
        invoice = self.get_object()
        try:
            invoice = cancel_invoice(invoice, user=request.user)
        except InvoicePostingError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(InvoiceSerializer(invoice, context={'request': request}).data)

    @action(detail=True, methods=['post'], url_path='mark_submitted')
    def mark_submitted(self, request, pk=None):
        invoice = self.get_object()
        try:
            invoice = mark_sri_submitted(invoice, user=request.user)
        except InvoicePostingError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(InvoiceSerializer(invoice, context={'request': request}).data)

    @action(detail=True, methods=['post'], url_path='mark_authorized')
    def mark_authorized(self, request, pk=None):
        invoice = self.get_object()
        authorization_number = request.data.get('authorization_number', '').strip()
        try:
            invoice = mark_sri_authorized(invoice, authorization_number, user=request.user)
        except InvoicePostingError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(InvoiceSerializer(invoice, context={'request': request}).data)

    @action(detail=True, methods=['post'], url_path='mark_rejected')
    def mark_rejected(self, request, pk=None):
        invoice = self.get_object()
        rejection_reason = request.data.get('rejection_reason', '').strip()
        try:
            invoice = mark_sri_rejected(invoice, rejection_reason, user=request.user)
        except InvoicePostingError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(InvoiceSerializer(invoice, context={'request': request}).data)

    @action(detail=True, methods=['get'], url_path='pdf', permission_classes=[IsAdminOrStaff])
    def pdf(self, request, pk=None):
        invoice = self.get_object()
        if invoice.status not in ('issued', 'paid'):
            return Response(
                {'error': 'PDF only available for issued or paid invoices.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        from documents.renderers.pdf import render_invoice_pdf
        try:
            pdf_bytes = render_invoice_pdf(invoice)
        except RuntimeError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        from django.http import HttpResponse
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        # M-02: strip header-injection characters from filename
        raw_name = f"factura_{invoice.invoice_number}.pdf"
        filename = raw_name.replace('\r', '').replace('\n', '').replace('"', '')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        from core.audit import log_action
        log_action(request.user, 'invoice.pdf_downloaded', invoice)
        return response

    @action(detail=True, methods=['get'], url_path='xml')
    def xml(self, request, pk=None):
        invoice = self.get_object()
        if invoice.status not in ('issued', 'paid'):
            return Response(
                {'error': 'XML only available for issued or paid invoices.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        from django.http import HttpResponse
        from .xml_generator import generate_sri_xml
        try:
            xml_str = generate_sri_xml(invoice.id)
        except (ValueError, Invoice.DoesNotExist) as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        # M-02: strip header-injection characters from filename
        raw_name = f"{invoice.invoice_number}.xml"
        filename = raw_name.replace('\r', '').replace('\n', '').replace('"', '')
        response = HttpResponse(
            xml_str.encode('utf-8'),
            content_type='application/xml; charset=utf-8',
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        from core.audit import log_action
        log_action(request.user, 'invoice.xml_downloaded', invoice)
        return response

    @action(detail=False, methods=['post'], url_path='quick', permission_classes=[IsAdminOrStaff])
    def quick(self, request):
        serializer = QuickInvoiceSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        company = request.user.company

        try:
            with transaction.atomic():
                # Resolve client
                client = None
                if not data['is_consumidor_final']:
                    try:
                        client = Client.objects.get(id=data['client_id'], company=company)
                    except Client.DoesNotExist:
                        return Response(
                            {'client_id': ['Cliente no encontrado.']},
                            status=status.HTTP_400_BAD_REQUEST,
                        )

                # Validate all products belong to company
                for line_data in data['lines']:
                    if line_data['product'].company_id != company.id:
                        return Response(
                            {'lines': ['Producto no encontrado.']},
                            status=status.HTTP_400_BAD_REQUEST,
                        )

                # Create draft invoice
                invoice = Invoice.objects.create(
                    company=company,
                    client=client,
                    date=timezone.localdate(),
                    status='draft',
                    is_consumidor_final=data['is_consumidor_final'],
                    payment_method=data['payment_method'],
                )

                # Create lines with unit_price snapshot
                line_objs = []
                for line_data in data['lines']:
                    product = line_data['product']
                    price = line_data.get('unit_price') or product.price
                    if price is None:
                        price = product.price
                    discount_rate = line_data.get('discount_rate') or Decimal('0.00')
                    fields = calculate_line(
                        product_price=price,
                        quantity=line_data['quantity'],
                        line_discount_rate=discount_rate,
                        company_tax_rate=company.tax_rate,
                        tax_type=product.tax_type,
                    )
                    line = InvoiceLine.objects.create(
                        invoice=invoice,
                        product=product,
                        quantity=line_data['quantity'],
                        **fields,
                    )
                    line_objs.append(line)

                # Calculate and persist invoice totals
                totals = calculate_invoice_totals(line_objs, Decimal('0.00'), company.tax_rate)
                Invoice.objects.filter(pk=invoice.pk).update(**totals)
                invoice.refresh_from_db()

                # Issue: assigns sequential, decrements stock, creates sales journal entry
                invoice = post_invoice_transaction(invoice.id, user=request.user)

                # Mark paid
                invoice.status = 'paid'
                invoice.paid_at = timezone.now()
                invoice.save(update_fields=['status', 'paid_at'])

                # Payment journal entry: Debit Caja, Credit AR
                caja = Account.objects.get(code='1.1.1', company=company)
                ar = Account.objects.get(code='1.1.2', company=company)
                payment_entry = JournalEntry.objects.create(
                    company=company,
                    invoice=invoice,
                    date=timezone.localdate(),
                    description=f"Cobro: {invoice.invoice_number}",
                    is_posted=True,
                )
                JournalEntryLine.objects.create(
                    journal_entry=payment_entry, account=caja, debit=invoice.total_amount,
                )
                JournalEntryLine.objects.create(
                    journal_entry=payment_entry, account=ar, credit=invoice.total_amount,
                )

                from core.audit import log_action
                log_action(request.user, 'invoice.paid', invoice)

        except InvoicePostingError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except Account.DoesNotExist as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)

        invoice.refresh_from_db()
        return Response(
            InvoiceSerializer(invoice, context={'request': request}).data,
            status=status.HTTP_201_CREATED,
        )
