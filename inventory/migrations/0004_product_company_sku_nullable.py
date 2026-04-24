import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0003_warehouse_product_warehouse'),
        ('core', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='product',
            name='company',
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='products',
                to='core.company',
            ),
        ),
        migrations.AlterField(
            model_name='product',
            name='sku',
            field=models.CharField(
                blank=True,
                help_text='Stock Keeping Unit or barcode.',
                max_length=100,
                null=True,
            ),
        ),
    ]
