from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0006_product_type_stock_inventory_repair'),
    ]

    operations = [
        migrations.AddField(
            model_name='product',
            name='tax_type',
            field=models.CharField(
                choices=[
                    ('standard', 'Standard IVA'),
                    ('zero_rated', 'Zero Rated IVA 0%'),
                    ('exempt', 'Exempt'),
                ],
                default='standard',
                max_length=20,
            ),
        ),
    ]
