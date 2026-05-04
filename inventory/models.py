from django.db import models
from django.db.models import Q


class Warehouse(models.Model):
    company = models.ForeignKey(
        "core.Company",
        on_delete=models.CASCADE,
        related_name="warehouses",
    )
    name = models.CharField(max_length=255)
    address = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "name"],
                name="unique_warehouse_name_per_company",
            )
        ]

    def __str__(self):
        return self.name


class Product(models.Model):
    PRODUCT_TYPE_CHOICES = [
        ('product', 'Product'),
        ('service', 'Service'),
    ]

    company = models.ForeignKey(
        'core.Company', on_delete=models.CASCADE, related_name='products',
    )
    name = models.CharField(max_length=255)
    product_type = models.CharField(
        max_length=20, choices=PRODUCT_TYPE_CHOICES, default='product'
    )
    TAX_TYPE_CHOICES = [
        ('standard', 'Standard IVA'),
        ('zero_rated', 'Zero Rated IVA 0%'),
        ('exempt', 'Exempt'),
    ]

    sku = models.CharField(max_length=100, null=True, blank=True, help_text="Stock Keeping Unit or barcode.")
    description = models.TextField(blank=True)
    tax_type = models.CharField(max_length=20, choices=TAX_TYPE_CHOICES, default='standard')
    cost = models.DecimalField(max_digits=10, decimal_places=2)
    price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    stock_quantity = models.PositiveIntegerField(default=0)
    supplier = models.ForeignKey(
        'suppliers.Supplier', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='products',
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['company', 'sku'],
                condition=Q(sku__isnull=False),
                name='unique_product_sku_per_company',
            )
        ]

    def __str__(self):
        return self.name


class InventoryMovement(models.Model):
    MOVEMENT_TYPES = [
        ('sale', 'Sale'),
        ('adjustment', 'Adjustment'),
        ('reversal', 'Reversal'),
    ]
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    invoice = models.ForeignKey(
        'invoicing.Invoice', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='inventory_movements',
    )
    movement_type = models.CharField(max_length=20, choices=MOVEMENT_TYPES)
    quantity_delta = models.IntegerField()
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.movement_type} {self.quantity_delta} of {self.product.name}"
