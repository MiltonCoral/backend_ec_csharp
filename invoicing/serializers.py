from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from .models import EcuadorianInvoiceDetails, Invoice, InvoiceLine
from .utils import calculate_invoice_totals, calculate_line


class SRIDetailsSerializer(serializers.ModelSerializer):
    class Meta:
        model = EcuadorianInvoiceDetails
        fields = [
            'sri_status',
            'access_key',
            'submitted_at',
            'sri_authorization_number',
            'sri_authorization_date',
            'rejection_reason',
        ]
        read_only_fields = fields


class InvoiceLineSerializer(serializers.ModelSerializer):
    discount_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal('0.00'), required=False
    )

    class Meta:
        model = InvoiceLine
        fields = [
            'id', 'product', 'description', 'quantity',
            'unit_price', 'cost_at_time_of_sale',
            'tax_type', 'tax_rate_applied',
            'discount_rate', 'discount_amount', 'subtotal',
        ]
        read_only_fields = [
            'unit_price', 'cost_at_time_of_sale',
            'tax_type', 'tax_rate_applied', 'discount_amount', 'subtotal',
        ]

    def validate_product(self, value):
        request = self.context.get('request')
        if request and value.company_id != request.user.company_id:
            raise serializers.ValidationError("Product does not belong to your company.")
        return value


class InvoiceListSerializer(serializers.ModelSerializer):
    invoice_number = serializers.ReadOnlyField()
    client_name = serializers.SerializerMethodField()
    sri_status = serializers.SerializerMethodField()

    class Meta:
        model = Invoice
        fields = [
            'id', 'invoice_number', 'client_name', 'date', 'status',
            'subtotal', 'tax_amount', 'total_amount', 'created_at',
            'sri_status',
        ]

    def get_client_name(self, obj):
        return obj.client.name if obj.client else None

    def get_sri_status(self, obj):
        details = getattr(obj, 'ecuadorianinvoicedetails', None)
        return details.sri_status if details else None


class InvoiceSerializer(serializers.ModelSerializer):
    lines = InvoiceLineSerializer(many=True, source='invoiceline_set', required=False, default=list)
    invoice_number = serializers.ReadOnlyField()
    date = serializers.DateField(required=False)
    discount_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal('0.00'), required=False
    )
    sri_details = SRIDetailsSerializer(source='ecuadorianinvoicedetails', read_only=True)

    class Meta:
        model = Invoice
        fields = [
            'id', 'invoice_number', 'client', 'establishment', 'emission_point',
            'sequential', 'date', 'status',
            'payment_method', 'is_consumidor_final',
            'subtotal', 'subtotal_standard', 'subtotal_zero', 'subtotal_exempt',
            'discount_rate', 'discount_amount',
            'tax_amount', 'total_amount',
            'issued_at', 'paid_at', 'created_at', 'updated_at', 'lines',
            'sri_details',
        ]
        read_only_fields = [
            'sequential', 'subtotal', 'subtotal_standard', 'subtotal_zero', 'subtotal_exempt',
            'discount_amount', 'tax_amount', 'total_amount',
            'issued_at', 'paid_at', 'created_at', 'updated_at', 'status',
        ]

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        if instance.client_id:
            ret['client'] = {
                'id': instance.client.id,
                'name': instance.client.name,
                'identifier_number': instance.client.identifier_number,
            }
        return ret

    def validate_client(self, value):
        request = self.context.get('request')
        if request and value is not None and value.company_id != request.user.company_id:
            raise serializers.ValidationError("Client does not belong to your company.")
        return value

    def _compute_lines(self, lines_data, company):
        computed = []
        for line_data in lines_data:
            product = line_data['product']
            quantity = line_data['quantity']
            line_discount_rate = line_data.get('discount_rate', Decimal('0.00'))
            fields = calculate_line(
                product_price=product.price,
                quantity=quantity,
                line_discount_rate=line_discount_rate,
                company_tax_rate=company.tax_rate,
                tax_type=product.tax_type,
            )
            computed.append({
                'product': product,
                'description': line_data.get('description', ''),
                'quantity': quantity,
                **fields,
            })
        return computed

    def create(self, validated_data):
        lines_data = validated_data.pop('invoiceline_set', [])
        validated_data.setdefault('date', timezone.localdate())
        company = self.context['request'].user.company
        discount_rate = validated_data.get('discount_rate', Decimal('0.00'))

        invoice = Invoice.objects.create(**validated_data)

        line_objs = []
        for line_data in self._compute_lines(lines_data, company):
            line = InvoiceLine.objects.create(invoice=invoice, **line_data)
            line_objs.append(line)

        totals = calculate_invoice_totals(line_objs, discount_rate, company.tax_rate)
        Invoice.objects.filter(pk=invoice.pk).update(**totals)
        invoice.refresh_from_db()
        return invoice

    def update(self, instance, validated_data):
        if instance.status != 'draft':
            raise serializers.ValidationError("Only draft invoices can be edited.")
        lines_data = validated_data.pop('invoiceline_set', None)
        needs_recalc = lines_data is not None or 'discount_rate' in validated_data
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if needs_recalc:
            company = self.context['request'].user.company
            if lines_data is not None:
                instance.invoiceline_set.all().delete()
                line_objs = []
                for line_data in self._compute_lines(lines_data, company):
                    line = InvoiceLine.objects.create(invoice=instance, **line_data)
                    line_objs.append(line)
            else:
                line_objs = list(instance.invoiceline_set.all())
            totals = calculate_invoice_totals(line_objs, instance.discount_rate, company.tax_rate)
            Invoice.objects.filter(pk=instance.pk).update(**totals)
            instance.refresh_from_db()

        return instance
