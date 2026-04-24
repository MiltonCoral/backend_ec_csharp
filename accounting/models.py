from django.db import models
from django.db.models import Q


class Account(models.Model):
    ACCOUNT_TYPES = (
        ('ASSET', 'Asset'),
        ('LIABILITY', 'Liability'),
        ('EQUITY', 'Equity'),
        ('INCOME', 'Income'),
        ('EXPENSE', 'Expense'),
    )
    company = models.ForeignKey(
        'core.Company', on_delete=models.CASCADE, related_name='accounts',
    )
    parent = models.ForeignKey(
        'self', null=True, blank=True, on_delete=models.CASCADE, related_name='children',
    )
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=50)
    account_type = models.CharField(max_length=10, choices=ACCOUNT_TYPES)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.code} - {self.name}"


class JournalEntry(models.Model):
    company = models.ForeignKey(
        'core.Company', on_delete=models.CASCADE, related_name='journal_entries',
    )
    invoice = models.ForeignKey(
        'invoicing.Invoice', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='journal_entries',
    )
    date = models.DateField()
    description = models.TextField()
    is_posted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Entry on {self.date}"


class JournalEntryLine(models.Model):
    journal_entry = models.ForeignKey(JournalEntry, on_delete=models.CASCADE)
    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    debit = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    credit = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=~Q(debit__gt=0, credit__gt=0),
                name='no_debit_and_credit_simultaneously',
            )
        ]

    def __str__(self):
        return f"Line for {self.account.name}"