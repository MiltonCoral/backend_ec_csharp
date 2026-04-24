import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('clients', '0001_initial'),
        ('core', '0001_initial'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='client',
            name='ruc',
        ),
        migrations.AddField(
            model_name='client',
            name='company',
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='clients',
                to='core.company',
            ),
        ),
        migrations.AddField(
            model_name='client',
            name='identifier_type',
            field=models.CharField(
                choices=[('ruc', 'RUC'), ('cedula', 'Cédula')],
                default='ruc',
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name='client',
            name='identifier_number',
            field=models.CharField(default='', max_length=13),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='client',
            name='created_at',
            field=models.DateTimeField(
                auto_now_add=True,
                default=django.utils.timezone.now,
            ),
            preserve_default=False,
        ),
        migrations.AlterUniqueTogether(
            name='client',
            unique_together={('company', 'identifier_number')},
        ),
    ]
