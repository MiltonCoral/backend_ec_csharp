import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0005_product_company_notnull'),
        ('invoicing', '0005_invoice_repair'),
    ]

    operations = [
        # Product: add product_type, rename current_stock → stock_quantity, add is_active, created_at
        migrations.AddField(
            model_name='product',
            name='product_type',
            field=models.CharField(
                choices=[('product', 'Product'), ('service', 'Service')],
                default='product',
                max_length=20,
            ),
        ),
        migrations.RenameField(
            model_name='product',
            old_name='current_stock',
            new_name='stock_quantity',
        ),
        migrations.AlterField(
            model_name='product',
            name='stock_quantity',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='product',
            name='is_active',
            field=models.BooleanField(default=True),
        ),
        migrations.AddField(
            model_name='product',
            name='created_at',
            field=models.DateTimeField(auto_now_add=True, default=django.utils.timezone.now),
            preserve_default=False,
        ),
        migrations.AddConstraint(
            model_name='product',
            constraint=models.UniqueConstraint(
                condition=Q(sku__isnull=False),
                fields=['company', 'sku'],
                name='unique_product_sku_per_company',
            ),
        ),
        # InventoryMovement: restructure to new schema
        migrations.RemoveField(model_name='inventorymovement', name='notes'),
        migrations.RemoveField(model_name='inventorymovement', name='date'),
        migrations.RemoveField(model_name='inventorymovement', name='quantity'),
        migrations.AlterField(
            model_name='inventorymovement',
            name='movement_type',
            field=models.CharField(
                choices=[('sale', 'Sale'), ('adjustment', 'Adjustment'), ('reversal', 'Reversal')],
                max_length=20,
            ),
        ),
        migrations.AlterField(
            model_name='inventorymovement',
            name='product',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                to='inventory.product',
            ),
        ),
        migrations.AddField(
            model_name='inventorymovement',
            name='quantity_delta',
            field=models.IntegerField(default=0),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='inventorymovement',
            name='note',
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name='inventorymovement',
            name='created_at',
            field=models.DateTimeField(auto_now_add=True, default=django.utils.timezone.now),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='inventorymovement',
            name='invoice',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='inventory_movements',
                to='invoicing.invoice',
            ),
        ),
    ]
