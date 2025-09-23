from rest_framework import serializers
from .models import Invoice, InvoiceLine, EcuadorianInvoiceDetails
from inventory.models import Product
from .services import post_invoice_transaction

class InvoiceLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = InvoiceLine
        fields = '__all__'
        read_only_fields = ['line_total']

# New serializer for SRI details
class EcuadorianInvoiceDetailsSerializer(serializers.ModelSerializer):
    class Meta:
        model = EcuadorianInvoiceDetails
        fields = '__all__'
        read_only_fields = ['invoice']

class InvoiceSerializer(serializers.ModelSerializer):
    lines = InvoiceLineSerializer(many=True, source='invoiceline_set')
    sri_details = EcuadorianInvoiceDetailsSerializer(required=False, source='ecuadorianinvoicedetails')

    class Meta:
        model = Invoice
        fields = '__all__'
        read_only_fields = ['total_amount']

    def create(self, validated_data):
        lines_data = validated_data.pop('invoiceline_set')
        sri_data = validated_data.pop('ecuadorianinvoicedetails', None)
        invoice = Invoice.objects.create(**validated_data)
        
        # Recalculate and save the invoice total
        total = 0
        for line_data in lines_data:
            line_data['line_total'] = line_data['quantity'] * line_data['price_per_unit']
            total += line_data['line_total']
            InvoiceLine.objects.create(invoice=invoice, **line_data)
        
        invoice.total_amount = total
        invoice.save()

        # Create SRI details if they were provided
        if sri_data:
            EcuadorianInvoiceDetails.objects.create(invoice=invoice, **sri_data)

        # Call the service layer function to handle the inventory and accounting updates
        post_invoice_transaction(invoice.id)

        return invoice