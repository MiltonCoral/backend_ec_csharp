import django.db.models.deletion
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):

    dependencies = [
        ('accounting', '0003_company_fks_notnull'),
        ('invoicing', '0005_invoice_repair'),
    ]

    operations = [
        # 0-11: JournalEntry → Invoice FK
        migrations.AddField(
            model_name='journalentry',
            name='invoice',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='journal_entries',
                to='invoicing.invoice',
            ),
        ),
        # 0-12: JournalEntryLine debit/credit mutual-exclusion constraint
        migrations.AlterField(
            model_name='journalentryline',
            name='account',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                to='accounting.account',
            ),
        ),
        migrations.AddConstraint(
            model_name='journalentryline',
            constraint=models.CheckConstraint(
                check=~Q(debit__gt=0, credit__gt=0),
                name='no_debit_and_credit_simultaneously',
            ),
        ),
        # 0-13: Account self-referential parent FK
        migrations.AddField(
            model_name='account',
            name='parent',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='children',
                to='accounting.account',
            ),
        ),
    ]
