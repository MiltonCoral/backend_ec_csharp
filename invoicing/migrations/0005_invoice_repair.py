import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('invoicing', '0004_invoice_company_notnull'),
        ('inventory', '0005_product_company_notnull'),
    ]

    operations = [
        # Remove is_paid, add status field and new invoice fields
        migrations.RemoveField(model_name='invoice', name='is_paid'),
        migrations.AddField(
            model_name='invoice',
            name='status',
            field=models.CharField(
                choices=[('draft', 'Draft'), ('issued', 'Issued'), ('paid', 'Paid'), ('cancelled', 'Cancelled')],
                default='draft',
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name='invoice',
            name='establishment',
            field=models.CharField(default='001', max_length=3),
        ),
        migrations.AddField(
            model_name='invoice',
            name='emission_point',
            field=models.CharField(default='001', max_length=3),
        ),
        migrations.AddField(
            model_name='invoice',
            name='sequential',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='invoice',
            name='subtotal',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=10),
        ),
        migrations.AddField(
            model_name='invoice',
            name='tax_amount',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=10),
        ),
        migrations.AddField(
            model_name='invoice',
            name='issued_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='invoice',
            name='paid_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='invoice',
            name='updated_at',
            field=models.DateTimeField(auto_now=True),
        ),
        migrations.AlterUniqueTogether(
            name='invoice',
            unique_together={('company', 'establishment', 'emission_point', 'sequential')},
        ),
        # InvoiceLine: replace price_per_unit+line_total with new fields
        migrations.RemoveField(model_name='invoiceline', name='price_per_unit'),
        migrations.RemoveField(model_name='invoiceline', name='line_total'),
        migrations.AddField(
            model_name='invoiceline',
            name='description',
            field=models.CharField(blank=True, max_length=255),
        ),
        migrations.AddField(
            model_name='invoiceline',
            name='unit_price',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=10),
        ),
        migrations.AddField(
            model_name='invoiceline',
            name='cost_at_time_of_sale',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=10),
        ),
        migrations.AddField(
            model_name='invoiceline',
            name='subtotal',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=10),
        ),
        migrations.AlterField(
            model_name='invoiceline',
            name='quantity',
            field=models.PositiveIntegerField(),
        ),
        migrations.AlterField(
            model_name='invoiceline',
            name='product',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                to='inventory.product',
            ),
        ),
    ]
