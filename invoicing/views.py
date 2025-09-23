from django.shortcuts import render
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from .models import Invoice
from .serializers import InvoiceSerializer
from .xml_generator import generate_sri_xml


class InvoiceViewSet(viewsets.ModelViewSet):
    queryset = Invoice.objects.all()
    serializer_class = InvoiceSerializer

    @action(detail=True, methods=['get'])
    def generate_xml(self, request, pk=None):
        """
        Generates the SRI XML for a specific invoice.
        """
        invoice = self.get_object()
        xml_string = generate_sri_xml(invoice.id)
        
        if xml_string:
            return Response(xml_string, content_type='application/xml')
        else:
            return Response({'error': 'Failed to generate XML'}, status=status.HTTP_400_BAD_REQUEST)
