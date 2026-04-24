from accounting.models import Account

CHART_OF_ACCOUNTS = [
    ('1.1.1', 'Caja',                   'ASSET'),
    ('1.1.2', 'Cuentas por Cobrar',     'ASSET'),
    ('2.1.3', 'IVA en Ventas por Pagar', 'LIABILITY'),
    ('4.1.1', 'Ingresos por Ventas',    'INCOME'),
    ('5.1.1', 'Costo de Ventas',        'EXPENSE'),
]


def seed_company_accounts(company):
    """Idempotently ensure the five required accounts exist for a company."""
    for code, name, account_type in CHART_OF_ACCOUNTS:
        Account.objects.get_or_create(
            company=company,
            code=code,
            defaults={'name': name, 'account_type': account_type},
        )
