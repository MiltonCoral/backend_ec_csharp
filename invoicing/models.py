from django.db import models
from inventory.models import Product
from clients.models import Client

# This is the basic model for the invoice
class Invoice(models.Model):
    invoice_number = models.CharField(max_length=50, unique=True)
    date = models.DateField()
    client = models.ForeignKey(Client, on_delete=models.CASCADE, null=True)
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    is_paid = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Invoice #{self.invoice_number} for {self.client.name}"

# This are the specific fields for the Ecuadorian invoices
class EcuadorianInvoiceDetails(models.Model):
    invoice = models.OneToOneField(Invoice, on_delete=models.CASCADE, primary_key=True)
    access_key = models.CharField(max_length=49, unique=True, help_text="Clave de Acceso.")
    sri_authorization_number = models.CharField(max_length=49, blank=True, null=True, help_text="Número de autorización del SRI.")
    sri_authorization_date = models.DateTimeField(blank=True, null=True)
    environment = models.CharField(max_length=10, help_text="Ambiente: PRUEBAS or PRODUCCION.")
    emission_type = models.CharField(max_length=10, help_text="Tipo de Emisión.")
    establishment = models.CharField(max_length=3, help_text="Código de establecimiento.")
    emission_point = models.CharField(max_length=3, help_text="Código de punto de emisión.")
    document_type = models.CharField(max_length=2, default='01', help_text="Tipo de documento (factura).")
    
    def __str__(self):
        return f"SRI details for Invoice #{self.invoice.invoice_number}"

# This are the details of the invoice
class InvoiceLine(models.Model):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    quantity = models.IntegerField()
    price_per_unit = models.DecimalField(max_digits=10, decimal_places=2)
    line_total = models.DecimalField(max_digits=10, decimal_places=2)
