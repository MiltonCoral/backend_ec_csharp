import secrets
import string

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from core.models import Company
from core.services import seed_company_accounts
from users.models import CustomUser


class Command(BaseCommand):
    help = 'Idempotently seeds the MVP with a company, admin user, and chart of accounts.'

    def handle(self, *args, **options):
        company, created = Company.objects.get_or_create(
            ruc='1790012369001',
            defaults={
                'name': 'ForgeFlow Labs S.A.',
                'address': 'Quito, Ecuador',
                'phone': '+593 2 000 0000',
                'tax_rate': '15.00',
            },
        )
        try:
            company.full_clean()
        except ValidationError as e:
            self.stderr.write(
                self.style.ERROR(f'Seed company failed validation: {e}')
            )
            raise CommandError('Seed aborted — invalid company data.')

        if created:
            self.stdout.write(f'Created company: {company.name}')
        else:
            self.stdout.write(f'Company already exists: {company.name}')

        user, user_created = CustomUser.objects.get_or_create(
            email='admin@forgeflow.local',
            defaults={
                'username': 'admin@forgeflow.local',
                'role': 'admin',
                'company': company,
                'is_staff': True,
                'is_superuser': True,
            },
        )
        if user_created:
            alphabet = string.ascii_letters + string.digits
            password = ''.join(secrets.choice(alphabet) for _ in range(16))
            user.set_password(password)
            user.save()
            self.stdout.write(self.style.SUCCESS(
                f'\nAdmin user created\n'
                f'  Email:    {user.email}\n'
                f'  Password: {password}\n'
                f'\nSave this password — it will not be shown again.\n'
            ))
        else:
            self.stdout.write('Seed data already exists. Nothing created.')

        seed_company_accounts(company)
        self.stdout.write(self.style.SUCCESS('Seed complete.'))
