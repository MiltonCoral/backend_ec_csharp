import decimal
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('invoicing', '0006_ecuadorianinvoicedetails'),
    ]

    operations = [
        # Invoice new fields
        migrations.AddField(
            model_name='invoice',
            name='subtotal_standard',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=10),
        ),
        migrations.AddField(
            model_name='invoice',
            name='subtotal_zero',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=10),
        ),
        migrations.AddField(
            model_name='invoice',
            name='subtotal_exempt',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=10),
        ),
        migrations.AddField(
            model_name='invoice',
            name='discount_rate',
            field=models.DecimalField(decimal_places=2, default=decimal.Decimal('0.00'), max_digits=5),
        ),
        migrations.AddField(
            model_name='invoice',
            name='discount_amount',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=10),
        ),
        # InvoiceLine new fields
        migrations.AddField(
            model_name='invoiceline',
            name='tax_type',
            field=models.CharField(default='standard', max_length=20),
        ),
        migrations.AddField(
            model_name='invoiceline',
            name='tax_rate_applied',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=5),
        ),
        migrations.AddField(
            model_name='invoiceline',
            name='discount_rate',
            field=models.DecimalField(decimal_places=2, default=decimal.Decimal('0.00'), max_digits=5),
        ),
        migrations.AddField(
            model_name='invoiceline',
            name='discount_amount',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=10),
        ),
    ]
