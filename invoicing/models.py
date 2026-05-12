from decimal import Decimal

from django.db import models

from clients.models import Client
from inventory.models import Product


class Invoice(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('issued', 'Issued'),
        ('paid', 'Paid'),
        ('cancelled', 'Cancelled'),
    ]

    company = models.ForeignKey(
        'core.Company', on_delete=models.CASCADE, related_name='invoices',
    )
    client = models.ForeignKey(Client, on_delete=models.PROTECT, null=True)
    establishment = models.CharField(max_length=3, default='001')
    emission_point = models.CharField(max_length=3, default='001')
    sequential = models.PositiveIntegerField(default=0)
    date = models.DateField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    subtotal_standard = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    subtotal_zero = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    subtotal_exempt = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    discount_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.00'))
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    tax_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    PAYMENT_METHOD_CHOICES = [
        ('cash',     'Efectivo'),
        ('card',     'Tarjeta'),
        ('transfer', 'Transferencia'),
    ]
    payment_method = models.CharField(
        max_length=20, choices=PAYMENT_METHOD_CHOICES, blank=True, default='',
    )
    is_consumidor_final = models.BooleanField(default=False)
    issued_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [('company', 'establishment', 'emission_point', 'sequential')]

    @property
    def invoice_number(self):
        return f"{self.establishment}-{self.emission_point}-{self.sequential:09d}"

    def __str__(self):
        return f"Invoice {self.invoice_number}"


class EcuadorianInvoiceDetails(models.Model):
    SRI_STATUS_CHOICES = [
        ('pending',    'Pendiente'),
        ('submitted',  'Enviado al SRI'),
        ('authorized', 'Autorizado'),
        ('rejected',   'Rechazado'),
    ]

    invoice = models.OneToOneField(Invoice, on_delete=models.CASCADE, primary_key=True)
    access_key = models.CharField(max_length=49, unique=True, help_text="Clave de Acceso.")
    sri_authorization_number = models.CharField(max_length=49, blank=True, null=True, help_text="Número de autorización del SRI.")
    sri_authorization_date = models.DateTimeField(blank=True, null=True)
    environment = models.CharField(max_length=10, help_text="Ambiente: PRUEBAS or PRODUCCION.")
    emission_type = models.CharField(max_length=10, help_text="Tipo de Emisión.")
    establishment = models.CharField(max_length=3, help_text="Código de establecimiento.")
    emission_point = models.CharField(max_length=3, help_text="Código de punto de emisión.")
    document_type = models.CharField(max_length=2, default='01', help_text="Tipo de documento (factura).")
    numeric_code = models.CharField(max_length=8, blank=True, default='', help_text="Código numérico aleatorio (8 dígitos) para la claveAcceso.")
    sri_status = models.CharField(max_length=20, choices=SRI_STATUS_CHOICES, default='pending')
    submitted_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True, default='')

    def __str__(self):
        return f"SRI details for Invoice {self.invoice.invoice_number}"


class InvoiceLine(models.Model):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    description = models.CharField(max_length=255, blank=True)
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    cost_at_time_of_sale = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    tax_type = models.CharField(max_length=20, default='standard')
    tax_rate_applied = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    discount_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0.00'))
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=0)
