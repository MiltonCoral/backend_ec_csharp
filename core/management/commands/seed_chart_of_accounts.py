from django.core.management.base import BaseCommand

from accounting.models import Account
from core.models import Company
from core.services import CHART_OF_ACCOUNTS, seed_company_accounts


class Command(BaseCommand):
    help = 'Idempotently seeds the chart of accounts for one or all active companies.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--company-id', type=int, dest='company_id',
            help='Seed only the company with this ID.',
        )

    def handle(self, *args, **options):
        company_id = options.get('company_id')
        if company_id:
            try:
                companies = [Company.objects.get(pk=company_id)]
            except Company.DoesNotExist:
                self.stderr.write(self.style.ERROR(f'Company {company_id} not found.'))
                return
        else:
            companies = list(Company.objects.filter(is_active=True))

        for company in companies:
            self.stdout.write(f'\nCompany: {company.name} (id={company.id})')
            for code, name, account_type in CHART_OF_ACCOUNTS:
                _, created = Account.objects.get_or_create(
                    company=company,
                    code=code,
                    defaults={'name': name, 'account_type': account_type},
                )
                if created:
                    self.stdout.write(self.style.SUCCESS(f'  Created: {code} {name}'))
                else:
                    self.stdout.write(f'  Exists:  {code} {name} (skipped)')

        self.stdout.write(self.style.SUCCESS('\nDone.'))
