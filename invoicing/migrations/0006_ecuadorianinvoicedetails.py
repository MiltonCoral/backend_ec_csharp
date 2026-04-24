import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('invoicing', '0005_invoice_repair'),
    ]

    operations = [
        migrations.CreateModel(
            name='EcuadorianInvoiceDetails',
            fields=[
                ('invoice', models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE,
                    primary_key=True,
                    serialize=False,
                    to='invoicing.invoice',
                )),
                ('access_key', models.CharField(max_length=49, unique=True)),
                ('sri_authorization_number', models.CharField(blank=True, max_length=49, null=True)),
                ('sri_authorization_date', models.DateTimeField(blank=True, null=True)),
                ('environment', models.CharField(max_length=10)),
                ('emission_type', models.CharField(max_length=10)),
                ('establishment', models.CharField(max_length=3)),
                ('emission_point', models.CharField(max_length=3)),
                ('document_type', models.CharField(default='01', max_length=2)),
            ],
        ),
    ]
