import secrets
import string
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounting.models import Account
from clients.models import Client
from core.models import Company
from core.services import seed_company_accounts
from inventory.models import Product
from invoicing.models import Invoice, InvoiceLine
from invoicing.services import InvoicePostingError, pay_invoice, post_invoice_transaction
from invoicing.utils import calculate_invoice_totals, calculate_line
from users.models import CustomUser

_ZERO = Decimal('0.00')
_REQUIRED_ACCOUNTS = {'1.1.1', '1.1.2', '2.1.3', '4.1.1', '5.1.1'}


def _create_draft_invoice(company, client, line_specs):
    """Create a draft invoice with computed line totals.

    line_specs: list of (product, quantity) tuples.
    Returns saved Invoice instance (status='draft').
    """
    invoice = Invoice.objects.create(
        company=company,
        client=client,
        date=timezone.localdate(),
    )
    line_objs = []
    for product, quantity in line_specs:
        fields = calculate_line(
            product_price=product.price,
            quantity=quantity,
            line_discount_rate=_ZERO,
            company_tax_rate=company.tax_rate,
            tax_type=product.tax_type,
        )
        line = InvoiceLine.objects.create(
            invoice=invoice,
            product=product,
            description=product.name,
            quantity=quantity,
            **fields,
        )
        line_objs.append(line)
    totals = calculate_invoice_totals(line_objs, _ZERO, company.tax_rate)
    Invoice.objects.filter(pk=invoice.pk).update(**totals)
    invoice.refresh_from_db()
    return invoice


class Command(BaseCommand):
    help = (
        'Idempotently seeds the MVP: company, admin user, chart of accounts, '
        '3 demo products, 2 demo clients, and 2 demo invoices (one issued, one paid).'
    )

    def handle(self, *args, **options):
        with transaction.atomic():
            self._seed(*args, **options)

    def _seed(self, *args, **options):
        # ── Company ───────────────────────────────────────────────────────────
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
            self.stderr.write(self.style.ERROR(f'Seed company failed validation: {e}'))
            raise CommandError('Seed aborted — invalid company data.')

        if created:
            self.stdout.write(f'Created company: {company.name}')
        else:
            self.stdout.write(f'Company already exists: {company.name}')

        # ── Admin user ────────────────────────────────────────────────────────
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
            self.stdout.write('Admin user already exists.')

        # ── Chart of accounts ─────────────────────────────────────────────────
        seed_company_accounts(company)

        existing_codes = set(
            Account.objects.filter(company=company).values_list('code', flat=True)
        )
        missing = _REQUIRED_ACCOUNTS - existing_codes
        if missing:
            raise CommandError(
                f'Chart of accounts incomplete for {company.name}: '
                f'missing {sorted(missing)}. Run seed_chart_of_accounts first.'
            )
        self.stdout.write('Chart of accounts: OK')

        # ── Products ──────────────────────────────────────────────────────────
        cafe, p1 = Product.objects.get_or_create(
            company=company,
            sku='CAF-001',
            defaults={
                'name': 'Café Americano',
                'product_type': 'product',
                'tax_type': 'standard',
                'cost': Decimal('0.50'),
                'price': Decimal('1.50'),
                'stock_quantity': 100,
            },
        )
        self.stdout.write(f'{"Created" if p1 else "Exists "}  product: {cafe.sku} — {cafe.name}')

        consultoria, p2 = Product.objects.get_or_create(
            company=company,
            sku='CON-001',
            defaults={
                'name': 'Consultoría por hora',
                'product_type': 'service',
                'tax_type': 'standard',
                'cost': Decimal('0.00'),
                'price': Decimal('25.00'),
                'stock_quantity': 0,
            },
        )
        self.stdout.write(f'{"Created" if p2 else "Exists "}  product: {consultoria.sku} — {consultoria.name}')

        agua, p3 = Product.objects.get_or_create(
            company=company,
            sku='AGU-001',
            defaults={
                'name': 'Agua embotellada',
                'product_type': 'product',
                'tax_type': 'zero_rated',
                'cost': Decimal('0.30'),
                'price': Decimal('0.75'),
                'stock_quantity': 50,
            },
        )
        self.stdout.write(f'{"Created" if p3 else "Exists "}  product: {agua.sku} — {agua.name}')

        # ── Clients ───────────────────────────────────────────────────────────
        maria, c1 = Client.objects.get_or_create(
            company=company,
            identifier_number='1710034065',
            defaults={
                'name': 'María González',
                'identifier_type': 'cedula',
                'email': 'maria@example.com',
            },
        )
        self.stdout.write(f'{"Created" if c1 else "Exists "}  client: {maria.name}')

        comercial, c2 = Client.objects.get_or_create(
            company=company,
            identifier_number='1790085783001',
            defaults={
                'name': 'Comercial Pérez S.A.',
                'identifier_type': 'ruc',
                'email': 'contacto@comercialperez.com',
            },
        )
        self.stdout.write(f'{"Created" if c2 else "Exists "}  client: {comercial.name}')

        # ── Invoices ──────────────────────────────────────────────────────────
        if Invoice.objects.filter(company=company).exists():
            self.stdout.write('Invoices already exist for this company — skipping invoice creation.')
        else:
            try:
                # Invoice 1 — issued, not paid
                # Lines: 2× Café Americano + 1× Agua embotellada
                draft1 = _create_draft_invoice(company, maria, [(cafe, 2), (agua, 1)])
                inv1 = post_invoice_transaction(draft1.id)
                self.stdout.write(self.style.SUCCESS(
                    f'Created invoice 1: {inv1.invoice_number} — issued  '
                    f'(total: {inv1.total_amount})'
                ))

                # Invoice 2 — paid
                # Lines: 1× Consultoría por hora
                draft2 = _create_draft_invoice(company, comercial, [(consultoria, 1)])
                inv2 = post_invoice_transaction(draft2.id)
                inv2 = pay_invoice(inv2)
                self.stdout.write(self.style.SUCCESS(
                    f'Created invoice 2: {inv2.invoice_number} — paid    '
                    f'(total: {inv2.total_amount})'
                ))

            except InvoicePostingError as e:
                raise CommandError(f'Invoice creation failed: {e}')

        self.stdout.write(self.style.SUCCESS('Seed complete.'))
