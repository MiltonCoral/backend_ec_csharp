import datetime
from decimal import Decimal

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from accounting.models import Account, JournalEntry
from clients.models import Client
from core.models import AuditLog, Company
from inventory.models import InventoryMovement, Product
from users.models import CustomUser

from .models import EcuadorianInvoiceDetails, Invoice, InvoiceLine
from .services import InvoicePostingError, post_invoice_transaction
from .utils import calculate_invoice_totals, generate_access_key, generate_numeric_code, _modulo11


# ── Fixture helpers ───────────────────────────────────────────────────────────

def make_company(ruc, name='Test Co', tax_rate='15.00'):
    return Company.objects.create(ruc=ruc, name=name, tax_rate=Decimal(tax_rate))


def make_user(company, username, role='staff'):
    user = CustomUser.objects.create_user(
        username=username, email=f'{username}@test.local', password='pass', role=role,
    )
    user.company = company
    user.save()
    return user


def auth_client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def seed_accounts(company):
    Account.objects.create(company=company, code='1.1.2', name='AR', account_type='ASSET')
    Account.objects.create(company=company, code='4.1.1', name='Revenue', account_type='INCOME')
    Account.objects.create(company=company, code='2.1.3', name='IVA', account_type='LIABILITY')


def make_product(company, product_type='product', price='10.00', cost='5.00', stock=20,
                 tax_type='standard'):
    return Product.objects.create(
        company=company, name='Widget',
        cost=Decimal(cost), price=Decimal(price),
        product_type=product_type, stock_quantity=stock,
        tax_type=tax_type,
    )


def make_client(company):
    return Client.objects.create(
        company=company, name='Test Client',
        identifier_type='ruc', identifier_number='1700000000010',
    )


def make_draft_invoice(company, client, lines):
    """Create a draft invoice with properly computed line fields."""
    invoice = Invoice.objects.create(company=company, client=client, date='2026-01-01')
    line_objs = []
    for product, qty in lines:
        tax_type = getattr(product, 'tax_type', 'standard')
        unit_price = product.price
        gross = (unit_price * qty).quantize(Decimal('0.01'))
        tax_rate_applied = company.tax_rate if tax_type == 'standard' else Decimal('0.00')
        line = InvoiceLine.objects.create(
            invoice=invoice,
            product=product,
            quantity=qty,
            unit_price=unit_price,
            tax_type=tax_type,
            tax_rate_applied=tax_rate_applied,
            discount_rate=Decimal('0.00'),
            discount_amount=Decimal('0.00'),
            subtotal=gross,
        )
        line_objs.append(line)
    totals = calculate_invoice_totals(line_objs, Decimal('0.00'), company.tax_rate)
    Invoice.objects.filter(pk=invoice.pk).update(**totals)
    invoice.refresh_from_db()
    return invoice


# ── Invoice endpoint tests ────────────────────────────────────────────────────

class InvoiceCreateTests(TestCase):
    def setUp(self):
        self.co1 = make_company('1700000000001', 'Co1')
        self.co2 = make_company('1800000000000', 'Co2')
        self.u1 = make_user(self.co1, 'u1')
        self.u2 = make_user(self.co2, 'u2')
        self.c1 = auth_client(self.u1)
        self.client_obj = make_client(self.co1)
        self.product = make_product(self.co1)

    def test_create_draft_invoice_happy_path(self):
        res = self.c1.post('/api/invoices/', {
            'client': self.client_obj.id,
            'date': '2026-01-15',
            'lines': [{'product': self.product.id, 'quantity': 2}],
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data['status'], 'draft')
        self.assertEqual(len(res.data['lines']), 1)

    def test_create_unauthenticated_returns_401(self):
        res = APIClient().post('/api/invoices/', {
            'client': self.client_obj.id, 'date': '2026-01-15',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_retrieve_cross_company_returns_404(self):
        invoice = make_draft_invoice(self.co1, self.client_obj, [(self.product, 1)])
        res = auth_client(self.u2).get(f'/api/invoices/{invoice.id}/')
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    def test_create_invalid_date_returns_400(self):
        res = self.c1.post('/api/invoices/', {
            'client': self.client_obj.id,
            'date': 'not-a-date',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('date', res.data)

    def test_draft_totals_populated_at_creation(self):
        res = self.c1.post('/api/invoices/', {
            'client': self.client_obj.id,
            'date': '2026-01-15',
            'lines': [{'product': self.product.id, 'quantity': 2}],
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        # 2 × $10 = $20 subtotal, 15% IVA = $3, total = $23
        self.assertEqual(Decimal(res.data['subtotal']), Decimal('20.00'))
        self.assertEqual(Decimal(res.data['tax_amount']), Decimal('3.00'))
        self.assertEqual(Decimal(res.data['total_amount']), Decimal('23.00'))


class InvoiceIssueTests(TestCase):
    def setUp(self):
        self.co1 = make_company('1700000000001', 'Co1')
        self.co2 = make_company('1800000000000', 'Co2')
        self.u1 = make_user(self.co1, 'u1')
        self.u2 = make_user(self.co2, 'u2')
        self.c1 = auth_client(self.u1)
        seed_accounts(self.co1)
        self.client_obj = make_client(self.co1)
        self.product = make_product(self.co1, stock=10)
        self.invoice = make_draft_invoice(self.co1, self.client_obj, [(self.product, 2)])

    def test_issue_happy_path(self):
        res = self.c1.post(f'/api/invoices/{self.invoice.id}/issue/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['status'], 'issued')
        self.assertIsNotNone(res.data['invoice_number'])

    def test_issue_unauthenticated_returns_401(self):
        res = APIClient().post(f'/api/invoices/{self.invoice.id}/issue/')
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_issue_cross_company_returns_404(self):
        res = auth_client(self.u2).post(f'/api/invoices/{self.invoice.id}/issue/')
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    def test_issue_insufficient_stock_returns_400(self):
        self.product.stock_quantity = 1
        self.product.save()
        res = self.c1.post(f'/api/invoices/{self.invoice.id}/issue/')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_accountant_cannot_issue_invoice(self):
        accountant = make_user(self.co1, 'accountant1', role='accountant')
        res = auth_client(accountant).post(f'/api/invoices/{self.invoice.id}/issue/')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn('detail', res.data)


class InvoicePayTests(TestCase):
    def setUp(self):
        self.co1 = make_company('1700000000001', 'Co1')
        self.co2 = make_company('1800000000000', 'Co2')
        self.u1 = make_user(self.co1, 'u1')
        self.u2 = make_user(self.co2, 'u2')
        self.c1 = auth_client(self.u1)
        seed_accounts(self.co1)
        self.client_obj = make_client(self.co1)
        self.product = make_product(self.co1, stock=10)
        draft = make_draft_invoice(self.co1, self.client_obj, [(self.product, 1)])
        post_invoice_transaction(draft.id, user=self.u1)
        self.issued_invoice = draft

    def test_pay_happy_path(self):
        res = self.c1.post(f'/api/invoices/{self.issued_invoice.id}/pay/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['status'], 'paid')
        self.assertIsNotNone(res.data['paid_at'])

    def test_pay_unauthenticated_returns_401(self):
        res = APIClient().post(f'/api/invoices/{self.issued_invoice.id}/pay/')
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_pay_cross_company_returns_404(self):
        res = auth_client(self.u2).post(f'/api/invoices/{self.issued_invoice.id}/pay/')
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    def test_pay_draft_invoice_returns_400(self):
        draft = make_draft_invoice(self.co1, self.client_obj, [(self.product, 1)])
        res = self.c1.post(f'/api/invoices/{draft.id}/pay/')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)


class InvoiceCancelTests(TestCase):
    def setUp(self):
        self.co1 = make_company('1700000000001', 'Co1')
        self.co2 = make_company('1800000000000', 'Co2')
        self.u1 = make_user(self.co1, 'u1', role='admin')
        self.u2 = make_user(self.co2, 'u2', role='admin')
        self.c1 = auth_client(self.u1)
        seed_accounts(self.co1)
        self.client_obj = make_client(self.co1)
        self.product = make_product(self.co1, stock=10)

    def test_cancel_draft_happy_path(self):
        invoice = make_draft_invoice(self.co1, self.client_obj, [(self.product, 1)])
        res = self.c1.post(f'/api/invoices/{invoice.id}/cancel/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['status'], 'cancelled')

    def test_cancel_unauthenticated_returns_401(self):
        invoice = make_draft_invoice(self.co1, self.client_obj, [(self.product, 1)])
        res = APIClient().post(f'/api/invoices/{invoice.id}/cancel/')
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_cancel_cross_company_returns_404(self):
        invoice = make_draft_invoice(self.co1, self.client_obj, [(self.product, 1)])
        res = auth_client(self.u2).post(f'/api/invoices/{invoice.id}/cancel/')
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)

    def test_cancel_already_cancelled_returns_400(self):
        invoice = make_draft_invoice(self.co1, self.client_obj, [(self.product, 1)])
        invoice.status = 'cancelled'
        invoice.save()
        res = self.c1.post(f'/api/invoices/{invoice.id}/cancel/')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_cancel_requires_admin_role(self):
        staff_user = make_user(self.co1, 'staff1', role='staff')
        invoice = make_draft_invoice(self.co1, self.client_obj, [(self.product, 1)])
        res = auth_client(staff_user).post(f'/api/invoices/{invoice.id}/cancel/')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_cancel_creates_reversal_journal_entry(self):
        """Cancelling an issued invoice must create a reversal entry with the correct description."""
        invoice = make_draft_invoice(self.co1, self.client_obj, [(self.product, 2)])
        self.c1.post(f'/api/invoices/{invoice.id}/issue/')
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, 'issued')

        res = self.c1.post(f'/api/invoices/{invoice.id}/cancel/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        entries = JournalEntry.objects.filter(invoice=invoice).order_by('id')
        self.assertEqual(entries.count(), 2, 'Expected issuance entry + reversal entry')
        reversal = entries.last()
        self.assertEqual(
            reversal.description,
            f'Reversal — Invoice {invoice.invoice_number} cancelled.',
        )

    def test_cancel_reversal_net_zero_on_trial_balance(self):
        """After cancel, all journal entry lines for the invoice must net to zero."""
        invoice = make_draft_invoice(self.co1, self.client_obj, [(self.product, 2)])
        self.c1.post(f'/api/invoices/{invoice.id}/issue/')
        invoice.refresh_from_db()
        self.c1.post(f'/api/invoices/{invoice.id}/cancel/')

        from accounting.models import JournalEntryLine
        all_lines = JournalEntryLine.objects.filter(journal_entry__invoice=invoice)
        total_debits = sum(l.debit for l in all_lines)
        total_credits = sum(l.credit for l in all_lines)
        self.assertEqual(
            total_debits, total_credits,
            f'Net should be zero: debits={total_debits}, credits={total_credits}',
        )

    def test_cancel_rollback_on_missing_account(self):
        """If a required account is missing, cancel_invoice rolls back the entire transaction."""
        from django.core.exceptions import ValidationError as DjangoValidationError
        from accounting.models import JournalEntryLine
        from .services import cancel_invoice

        invoice = make_draft_invoice(self.co1, self.client_obj, [(self.product, 2)])
        post_invoice_transaction(invoice.id)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, 'issued')

        # Remove journal entry lines first (they hold a protected FK to Account),
        # then delete the accounts so the reversal journal entry cannot be built.
        JournalEntryLine.objects.filter(journal_entry__company=self.co1).delete()
        Account.objects.filter(company=self.co1).delete()

        with self.assertRaises(DjangoValidationError):
            cancel_invoice(invoice)

        invoice.refresh_from_db()
        self.assertEqual(invoice.status, 'issued', 'Transaction must have rolled back')


# ── post_invoice_transaction service tests ────────────────────────────────────

class PostInvoiceTransactionTests(TestCase):
    def setUp(self):
        self.company = make_company('1700000000001')
        seed_accounts(self.company)
        self.client_obj = make_client(self.company)
        self.product = make_product(self.company, price='10.00', cost='5.00', stock=20)
        self.service = make_product(
            self.company, product_type='service', price='50.00', cost='0.00', stock=0,
        )
        self.service.name = 'Consulting'
        self.service.save()

    def _draft(self, lines):
        return make_draft_invoice(self.company, self.client_obj, lines)

    def test_issues_invoice_status(self):
        invoice = self._draft([(self.product, 2)])
        result = post_invoice_transaction(invoice.id)
        self.assertEqual(result.status, 'issued')

    def test_sequential_counter_increments(self):
        self.assertEqual(self.company.last_invoice_sequential, 0)
        invoice = self._draft([(self.product, 1)])
        post_invoice_transaction(invoice.id)
        self.company.refresh_from_db()
        self.assertEqual(self.company.last_invoice_sequential, 1)
        invoice2 = self._draft([(self.product, 1)])
        post_invoice_transaction(invoice2.id)
        self.company.refresh_from_db()
        self.assertEqual(self.company.last_invoice_sequential, 2)

    def test_double_post_raises_error(self):
        invoice = self._draft([(self.product, 1)])
        post_invoice_transaction(invoice.id)
        with self.assertRaises(InvoicePostingError):
            post_invoice_transaction(invoice.id)

    def test_insufficient_stock_raises_error(self):
        self.product.stock_quantity = 1
        self.product.save()
        invoice = self._draft([(self.product, 5)])
        with self.assertRaises(InvoicePostingError):
            post_invoice_transaction(invoice.id)

    def test_creates_inventory_movement_for_physical_product(self):
        invoice = self._draft([(self.product, 3)])
        post_invoice_transaction(invoice.id)
        movements = InventoryMovement.objects.filter(invoice=invoice, movement_type='sale')
        self.assertEqual(movements.count(), 1)
        self.assertEqual(movements.first().quantity_delta, -3)

    def test_no_inventory_movement_for_service(self):
        invoice = self._draft([(self.service, 2)])
        post_invoice_transaction(invoice.id)
        self.assertEqual(InventoryMovement.objects.filter(invoice=invoice).count(), 0)

    def test_decrements_stock_quantity(self):
        initial = self.product.stock_quantity
        invoice = self._draft([(self.product, 4)])
        post_invoice_transaction(invoice.id)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, initial - 4)

    def test_snapshots_cost_at_issue_time(self):
        invoice = self._draft([(self.product, 1)])
        post_invoice_transaction(invoice.id)
        line = invoice.invoiceline_set.first()
        self.assertEqual(line.cost_at_time_of_sale, self.product.cost)

    def test_price_locked_at_draft_creation(self):
        """unit_price is set at draft creation and not changed at issue."""
        invoice = self._draft([(self.product, 1)])
        original_price = invoice.invoiceline_set.first().unit_price
        self.assertEqual(original_price, self.product.price)
        # Changing product price after draft should not affect issued line
        self.product.price = Decimal('99.00')
        self.product.save()
        post_invoice_transaction(invoice.id)
        line = invoice.invoiceline_set.first()
        self.assertEqual(line.unit_price, original_price)

    def test_iva_calculation(self):
        # 2 units × $10 = $20 subtotal; 15% IVA = $3.00; total = $23.00
        invoice = self._draft([(self.product, 2)])
        result = post_invoice_transaction(invoice.id)
        self.assertEqual(result.subtotal, Decimal('20.00'))
        self.assertEqual(result.tax_amount, Decimal('3.00'))
        self.assertEqual(result.total_amount, Decimal('23.00'))

    def test_creates_journal_entry_with_three_lines(self):
        invoice = self._draft([(self.product, 2)])
        post_invoice_transaction(invoice.id)
        entry = JournalEntry.objects.get(invoice=invoice)
        self.assertTrue(entry.is_posted)
        lines = entry.journalentryline_set.all()
        self.assertEqual(lines.count(), 3)
        total_debit = sum(l.debit for l in lines)
        total_credit = sum(l.credit for l in lines)
        self.assertEqual(total_debit, total_credit)


# ── T7: Mixed tax type invoice calculation ────────────────────────────────────

class MixedTaxInvoiceTests(TestCase):
    """T7: Invoice with standard + zero_rated + exempt lines, line discount + invoice discount."""

    def setUp(self):
        self.company = make_company('1700000000001')
        seed_accounts(self.company)
        self.client_obj = make_client(self.company)

        self.standard_product = make_product(
            self.company, price='100.00', cost='50.00', stock=100, tax_type='standard'
        )
        self.zero_product = make_product(
            self.company, price='50.00', cost='20.00', stock=100, tax_type='zero_rated'
        )
        self.exempt_product = make_product(
            self.company, price='30.00', cost='10.00', stock=100, tax_type='exempt'
        )

    def test_mixed_tax_calculation_via_api(self):
        u = make_user(self.company, 'u1')
        c = auth_client(u)

        self.standard_product.name = 'Std'
        self.standard_product.save()
        self.zero_product.name = 'Zero'
        self.zero_product.save()
        self.exempt_product.name = 'Exempt'
        self.exempt_product.save()

        res = c.post('/api/invoices/', {
            'client': self.client_obj.id,
            'date': '2026-01-15',
            'discount_rate': '10.00',
            'lines': [
                {'product': self.standard_product.id, 'quantity': 1, 'discount_rate': '5.00'},
                {'product': self.zero_product.id, 'quantity': 1},
                {'product': self.exempt_product.id, 'quantity': 1},
            ],
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        data = res.data

        # Line calculations:
        # Standard: $100 × (1 - 5%) = $95.00 net
        # Zero: $50.00 net
        # Exempt: $30.00 net
        self.assertEqual(Decimal(data['subtotal_standard']), Decimal('95.00'))
        self.assertEqual(Decimal(data['subtotal_zero']), Decimal('50.00'))
        self.assertEqual(Decimal(data['subtotal_exempt']), Decimal('30.00'))

        # subtotal = 95 + 50 + 30 = 175
        self.assertEqual(Decimal(data['subtotal']), Decimal('175.00'))

        # invoice_discount = 175 × 10% = 17.50
        self.assertEqual(Decimal(data['discount_amount']), Decimal('17.50'))

        # taxable_base = 95 - (17.50 × 95/175) = 95 - 9.50 = 85.50
        # tax = 85.50 × 15% = 12.825 → ROUND_HALF_UP → 12.83
        expected_tax = (Decimal('85.50') * Decimal('15') / Decimal('100')).quantize(
            Decimal('0.01'), rounding='ROUND_HALF_UP')
        self.assertEqual(Decimal(data['tax_amount']), expected_tax)

        # total = 175 - 17.50 + tax_amount
        expected_total = Decimal('175.00') - Decimal('17.50') + expected_tax
        self.assertEqual(Decimal(data['total_amount']), expected_total)

    def test_mixed_tax_post_transaction(self):
        """T7 service-layer assertion with exact Decimal comparison."""
        invoice = Invoice.objects.create(
            company=self.company, client=self.client_obj,
            date='2026-01-01', discount_rate=Decimal('10.00'),
        )
        # Standard line with 5% discount
        std_gross = (Decimal('100.00') * 1).quantize(Decimal('0.01'))
        std_discount = (std_gross * Decimal('5') / Decimal('100')).quantize(Decimal('0.01'))
        std_net = std_gross - std_discount
        InvoiceLine.objects.create(
            invoice=invoice, product=self.standard_product, quantity=1,
            unit_price=Decimal('100.00'), tax_type='standard',
            tax_rate_applied=Decimal('15.00'),
            discount_rate=Decimal('5.00'), discount_amount=std_discount,
            subtotal=std_net,
        )
        # Zero-rated line
        InvoiceLine.objects.create(
            invoice=invoice, product=self.zero_product, quantity=1,
            unit_price=Decimal('50.00'), tax_type='zero_rated',
            tax_rate_applied=Decimal('0.00'),
            discount_rate=Decimal('0.00'), discount_amount=Decimal('0.00'),
            subtotal=Decimal('50.00'),
        )
        # Exempt line
        InvoiceLine.objects.create(
            invoice=invoice, product=self.exempt_product, quantity=1,
            unit_price=Decimal('30.00'), tax_type='exempt',
            tax_rate_applied=Decimal('0.00'),
            discount_rate=Decimal('0.00'), discount_amount=Decimal('0.00'),
            subtotal=Decimal('30.00'),
        )
        # Recalculate draft totals
        lines = list(invoice.invoiceline_set.all())
        from .utils import calculate_invoice_totals
        totals = calculate_invoice_totals(lines, Decimal('10.00'), self.company.tax_rate)
        Invoice.objects.filter(pk=invoice.pk).update(**totals)
        invoice.refresh_from_db()

        result = post_invoice_transaction(invoice.id)

        self.assertEqual(result.subtotal_standard, Decimal('95.00'))
        self.assertEqual(result.subtotal_zero, Decimal('50.00'))
        self.assertEqual(result.subtotal_exempt, Decimal('30.00'))
        self.assertEqual(result.subtotal, Decimal('175.00'))
        self.assertEqual(result.discount_amount, Decimal('17.50'))

        taxable_base = Decimal('95.00') - (Decimal('17.50') * Decimal('95') / Decimal('175'))
        taxable_base = taxable_base.quantize(Decimal('0.01'), rounding='ROUND_HALF_UP')
        expected_tax = (taxable_base * Decimal('15') / Decimal('100')).quantize(
            Decimal('0.01'), rounding='ROUND_HALF_UP')
        self.assertEqual(result.tax_amount, expected_tax)
        self.assertEqual(result.total_amount, Decimal('175.00') - Decimal('17.50') + expected_tax)


# ── T8: Trial balance imbalance detection ────────────────────────────────────

class TrialBalanceImbalanceTest(TestCase):
    def setUp(self):
        self.company = make_company('1700000000001')
        seed_accounts(self.company)
        self.u = make_user(self.company, 'accountant1', role='accountant')
        self.c = auth_client(self.u)

    def test_is_balanced_false_when_corrupted(self):
        from accounting.models import JournalEntry, JournalEntryLine
        entry = JournalEntry.objects.create(
            company=self.company, date='2026-01-01',
            description='Corrupted entry', is_posted=True,
        )
        ar = Account.objects.get(company=self.company, code='1.1.2')
        JournalEntryLine.objects.create(journal_entry=entry, account=ar, debit=Decimal('100.00'))
        # Intentionally omit the credit line — total debits ≠ total credits

        res = self.c.get('/api/reports/trial-balance/?date_to=2026-12-31')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertFalse(res.data['summary']['is_balanced'])


# ── T10: Audit log after invoice issue ───────────────────────────────────────

class AuditLogTest(TestCase):
    def setUp(self):
        self.company = make_company('1700000000001')
        seed_accounts(self.company)
        self.client_obj = make_client(self.company)
        self.product = make_product(self.company, stock=10)
        self.user = make_user(self.company, 'admin1', role='admin')

    def test_audit_log_created_on_invoice_issue(self):
        invoice = make_draft_invoice(self.company, self.client_obj, [(self.product, 1)])
        post_invoice_transaction(invoice.id, user=self.user)
        log = AuditLog.objects.filter(
            action='invoice.issued', object_id=invoice.id,
        ).first()
        self.assertIsNotNone(log)
        self.assertEqual(log.object_id, invoice.id)
        self.assertEqual(log.company, self.company)


# ── PUT recalculation tests ───────────────────────────────────────────────────

class InvoicePutRecalculationTests(TestCase):
    def setUp(self):
        self.co = make_company('1700000000001')
        self.user = make_user(self.co, 'u1')
        self.c = auth_client(self.user)
        self.client_obj = make_client(self.co)
        self.product = make_product(self.co, price='100.00', stock=10)

    def test_put_invoice_discount_only_recalculates_total(self):
        """PATCH with only discount_rate (no lines) must recalculate totals using existing lines."""
        res = self.c.post('/api/invoices/', {
            'client': self.client_obj.id,
            'date': '2026-01-15',
            'lines': [{'product': self.product.id, 'quantity': 1}],
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        invoice_id = res.data['id']
        original_total = Decimal(res.data['total_amount'])

        patch_res = self.c.patch(f'/api/invoices/{invoice_id}/', {
            'discount_rate': '10.00',
        }, format='json')
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertGreater(Decimal(patch_res.data['discount_amount']), Decimal('0.00'))
        self.assertLess(Decimal(patch_res.data['total_amount']), original_total)


# ── Quick invoice tests ───────────────────────────────────────────────────────

def _seed_accounts(company):
    """Seed the five required accounts for quick invoice tests."""
    from core.services import seed_company_accounts
    seed_company_accounts(company)


class QuickInvoiceTests(TestCase):
    def setUp(self):
        self.co = make_company('1700000000099', 'QuickCo')
        _seed_accounts(self.co)
        self.admin = make_user(self.co, 'qadmin', role='admin')
        self.staff = make_user(self.co, 'qstaff', role='staff')
        self.accountant = make_user(self.co, 'qacc', role='accountant')
        self.client_obj = make_client(self.co)
        self.product = make_product(self.co, price='50.00', cost='20.00', stock=20)
        self.c_admin = auth_client(self.admin)
        self.c_staff = auth_client(self.staff)
        self.c_acc = auth_client(self.accountant)

    def _payload(self, **overrides):
        base = {
            'is_consumidor_final': True,
            'lines': [{'product': self.product.id, 'quantity': 2}],
            'payment_method': 'cash',
        }
        base.update(overrides)
        return base

    def test_quick_invoice_consumidor_final(self):
        res = self.c_admin.post('/api/invoices/quick/', self._payload(), format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data['status'], 'paid')
        self.assertTrue(res.data['is_consumidor_final'])
        self.assertIsNone(res.data.get('client') if isinstance(res.data.get('client'), type(None)) else None if res.data.get('client') is None else None if not res.data.get('client') else False)
        self.assertIsNotNone(res.data['invoice_number'])
        # Stock decremented: 20 - 2 = 18
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 18)

    def test_quick_invoice_registered_client(self):
        payload = self._payload(
            is_consumidor_final=False,
            client_id=self.client_obj.id,
            payment_method='card',
        )
        res = self.c_admin.post('/api/invoices/quick/', payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data['status'], 'paid')
        self.assertIsNotNone(res.data.get('client'))

    def test_quick_invoice_requires_payment_method(self):
        payload = {
            'is_consumidor_final': True,
            'lines': [{'product': self.product.id, 'quantity': 1}],
        }
        res = self.c_admin.post('/api/invoices/quick/', payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('payment_method', res.data)

    def test_quick_invoice_stock_guard_rollback(self):
        payload = self._payload(
            lines=[{'product': self.product.id, 'quantity': 999}],
        )
        res = self.c_admin.post('/api/invoices/quick/', payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        # Invoice must not exist in database
        self.assertFalse(Invoice.objects.filter(payment_method='cash', status='paid').exists())
        # Stock unchanged
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 20)

    def test_quick_invoice_consumidor_final_requires_no_client(self):
        """is_consumidor_final=True succeeds without client_id."""
        payload = self._payload(is_consumidor_final=True)
        payload.pop('client_id', None)
        res = self.c_admin.post('/api/invoices/quick/', payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)

    def test_quick_invoice_cross_company_product_returns_400_opaque(self):
        """R-15: cross-company product ID must return 400 without revealing cross-tenant membership."""
        other_co = make_company('9990000000099', 'OtherCo')
        other_product = make_product(other_co, price='10.00', cost='5.00', stock=10)
        payload = self._payload(lines=[{'product': other_product.id, 'quantity': 1}])
        res = self.c_admin.post('/api/invoices/quick/', payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        # Must not reveal cross-tenant membership in response body
        response_text = str(res.data)
        self.assertNotIn('pertenece', response_text)
        self.assertNotIn('another company', response_text.lower())
        self.assertNotIn('other', response_text.lower())


# ── T-09B: XML Generator Tests ───────────────────────────────────────────────

import xml.etree.ElementTree as _ET


class XmlGeneratorTests(TestCase):
    """
    Tests for generate_sri_xml() — Factura v1.1.0, unsigned output only.

    All 29 required test methods are implemented. The XSD validation test
    (test_xml_validates_against_xsd) is a bonus that skips gracefully if lxml
    or the XSD file is not available in the container.
    """

    def setUp(self):
        # Company
        self.company = Company.objects.create(
            name="Test Company SA",
            ruc="1790012345001",
            address="Av. Test 123, Quito",
            tax_rate=Decimal("15.00"),
        )
        # Client
        self.client_obj = Client.objects.create(
            company=self.company,
            name="Test Client",
            identifier_type="ruc",
            identifier_number="0992345678001",
        )
        # Product
        self.product = Product.objects.create(
            company=self.company,
            name="Widget",
            sku="SKU-001",
            tax_type="standard",
            price=Decimal("10.00"),
            cost=Decimal("5.00"),
            stock_quantity=100,
        )
        # Invoice (issued, not consumidor final)
        self.invoice = Invoice.objects.create(
            company=self.company,
            client=self.client_obj,
            status="issued",
            date=datetime.date(2026, 1, 15),
            sequential=1,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("100.00"),
            subtotal_standard=Decimal("100.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("15.00"),
            total_amount=Decimal("115.00"),
        )
        # InvoiceLine
        self.line = InvoiceLine.objects.create(
            invoice=self.invoice,
            product=self.product,
            quantity=10,
            unit_price=Decimal("10.00"),
            subtotal=Decimal("100.00"),
            tax_type="standard",
            tax_rate_applied=Decimal("15.00"),
            discount_amount=Decimal("0.00"),
        )
        # EcuadorianInvoiceDetails
        self.sri_details = EcuadorianInvoiceDetails.objects.create(
            invoice=self.invoice,
            access_key="1" * 49,
            environment="PRUEBAS",
            emission_type="1",
            establishment="001",
            emission_point="001",
            document_type="01",
        )

    # --- Helper ---

    def _xml(self, invoice=None):
        """Generate XML and return the parsed root Element."""
        from .xml_generator import generate_sri_xml
        inv = invoice or self.invoice
        xml_str = generate_sri_xml(inv.id)
        return _ET.fromstring(xml_str)

    def _text(self, root, tag):
        """Find first element by tag and return its text."""
        el = root.find(".//" + tag)
        return el.text if el is not None else None

    # ── Tests ────────────────────────────────────────────────────────────────

    def test_xml_returns_string_not_none(self):
        """generate_sri_xml returns a non-None, non-empty string."""
        from .xml_generator import generate_sri_xml
        result = generate_sri_xml(self.invoice.id)
        self.assertIsNotNone(result)
        self.assertIsInstance(result, str)
        self.assertGreater(len(result), 0)

    def test_xml_no_placeholder_strings(self):
        """No placeholder strings remain in the generated XML."""
        from .xml_generator import generate_sri_xml
        xml_str = generate_sri_xml(self.invoice.id)
        for placeholder in [
            "Your Business Name",
            "Your RUC",
            "Your Business Address",
            "Your Establishment Address",
        ]:
            self.assertNotIn(placeholder, xml_str, f"Placeholder found: {placeholder!r}")

    def test_razon_social_from_company(self):
        root = self._xml()
        self.assertEqual(self._text(root, "razonSocial"), self.company.name)

    def test_ruc_from_company(self):
        root = self._xml()
        self.assertEqual(self._text(root, "ruc"), self.company.ruc)

    def test_dir_matriz_from_company_address(self):
        root = self._xml()
        self.assertEqual(self._text(root, "dirMatriz"), self.company.address)

    def test_ambiente_is_numeric_digit(self):
        """<ambiente> must contain '1' or '2', never 'PRUEBAS' or 'PRODUCCION'."""
        root = self._xml()
        ambiente = self._text(root, "ambiente")
        self.assertIn(ambiente, ("1", "2"))

    def test_tipo_emision_is_one(self):
        root = self._xml()
        self.assertEqual(self._text(root, "tipoEmision"), "1")

    def test_clave_acceso_is_49_digits_in_xml(self):
        """<claveAcceso> text must be exactly 49 characters, all digits."""
        root = self._xml()
        clave = self._text(root, "claveAcceso")
        self.assertIsNotNone(clave)
        self.assertEqual(len(clave), 49, f"Expected 49, got {len(clave)}")
        self.assertTrue(clave.isdigit(), f"claveAcceso not all digits: {clave!r}")

    def test_total_sin_impuestos_is_subtotal_minus_discount(self):
        expected = Decimal("100.00") - Decimal("0.00")
        root = self._xml()
        value = Decimal(self._text(root, "totalSinImpuestos"))
        self.assertEqual(value, expected)

    def test_total_descuento_from_invoice(self):
        root = self._xml()
        value = Decimal(self._text(root, "totalDescuento"))
        self.assertEqual(value, self.invoice.discount_amount)

    def test_importe_total_equals_total_amount(self):
        root = self._xml()
        value = Decimal(self._text(root, "importeTotal"))
        self.assertEqual(value, self.invoice.total_amount)

    def test_total_con_impuestos_has_child_totalimpuesto(self):
        root = self._xml()
        tci = root.find(".//totalConImpuestos")
        self.assertIsNotNone(tci)
        children = list(tci)
        self.assertGreater(len(children), 0, "<totalConImpuestos> has no children")

    def test_total_con_impuestos_not_text_node(self):
        """<totalConImpuestos> must have child elements, not be a text node."""
        root = self._xml()
        tci = root.find(".//totalConImpuestos")
        self.assertIsNotNone(tci)
        # text must be None or whitespace (no plain numeric text like '0.00')
        text = (tci.text or "").strip()
        self.assertEqual(text, "", f"<totalConImpuestos> has text: {text!r}")
        # must have at least one child
        self.assertGreater(len(list(tci)), 0)

    def test_pagos_structure_correct(self):
        """<pagos><pago><formaPago> exists; no bare <formaPago> in <infoFactura>."""
        root = self._xml()
        info_factura = root.find("infoFactura")
        self.assertIsNotNone(info_factura)

        # Bare <formaPago> must NOT be a direct child of <infoFactura>
        direct_tags = [child.tag for child in info_factura]
        self.assertNotIn(
            "formaPago", direct_tags,
            "Bare <formaPago> found as direct child of <infoFactura>"
        )

        # <pagos><pago><formaPago> must exist
        pagos = info_factura.find("pagos")
        self.assertIsNotNone(pagos, "<pagos> not found in <infoFactura>")
        pago = pagos.find("pago")
        self.assertIsNotNone(pago, "<pago> not found in <pagos>")
        forma_pago = pago.find("formaPago")
        self.assertIsNotNone(forma_pago, "<formaPago> not found in <pago>")

    def test_forma_pago_cash_maps_to_01(self):
        root = self._xml()
        forma_pago = root.find(".//pagos/pago/formaPago")
        self.assertIsNotNone(forma_pago)
        self.assertEqual(forma_pago.text, "01")

    def test_forma_pago_transfer_maps_to_20(self):
        self.invoice.payment_method = "transfer"
        self.invoice.save()
        root = self._xml()
        forma_pago = root.find(".//pagos/pago/formaPago")
        self.assertIsNotNone(forma_pago)
        self.assertEqual(forma_pago.text, "20")

    def test_tipo_id_ruc_is_04(self):
        """Client with identifier_type='ruc' → tipoIdentificacionComprador=04."""
        root = self._xml()
        tipo = self._text(root, "tipoIdentificacionComprador")
        self.assertEqual(tipo, "04")

    def test_tipo_id_cedula_is_05(self):
        """Client with identifier_type='cedula' → tipoIdentificacionComprador=05."""
        cedula_client = Client.objects.create(
            company=self.company,
            name="Cedula Client",
            identifier_type="cedula",
            identifier_number="1234567890",
        )
        self.invoice.client = cedula_client
        self.invoice.save()
        root = self._xml()
        tipo = self._text(root, "tipoIdentificacionComprador")
        self.assertEqual(tipo, "05")

    def test_consumidor_final_uses_07_and_masked_id(self):
        """Invoice with is_consumidor_final=True → tipo=07, id=9999999999999."""
        cf_invoice = Invoice.objects.create(
            company=self.company,
            client=None,
            is_consumidor_final=True,
            status="issued",
            date=datetime.date(2026, 1, 15),
            sequential=2,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("50.00"),
            subtotal_standard=Decimal("50.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("7.50"),
            total_amount=Decimal("57.50"),
        )
        InvoiceLine.objects.create(
            invoice=cf_invoice,
            product=self.product,
            quantity=5,
            unit_price=Decimal("10.00"),
            subtotal=Decimal("50.00"),
            tax_type="standard",
            tax_rate_applied=Decimal("15.00"),
            discount_amount=Decimal("0.00"),
        )
        EcuadorianInvoiceDetails.objects.create(
            invoice=cf_invoice,
            access_key="2" * 49,
            environment="PRUEBAS",
            emission_type="1",
            establishment="001",
            emission_point="001",
            document_type="01",
        )
        root = self._xml(invoice=cf_invoice)
        tipo = self._text(root, "tipoIdentificacionComprador")
        ident = self._text(root, "identificacionComprador")
        self.assertEqual(tipo, "07")
        self.assertEqual(ident, "9999999999999")

    def test_detalle_has_descuento_element(self):
        """Each <detalle> must include a <descuento> element."""
        root = self._xml()
        detalle = root.find(".//detalles/detalle")
        self.assertIsNotNone(detalle)
        descuento = detalle.find("descuento")
        self.assertIsNotNone(descuento, "<descuento> element missing from <detalle>")

    def test_precio_unitario_from_unit_price(self):
        root = self._xml()
        precio = self._text(root, "precioUnitario")
        self.assertIsNotNone(precio)
        self.assertEqual(Decimal(precio), self.line.unit_price)

    def test_precio_total_sin_impuesto_from_subtotal(self):
        root = self._xml()
        total = self._text(root, "precioTotalSinImpuesto")
        self.assertIsNotNone(total)
        self.assertEqual(Decimal(total), self.line.subtotal)

    def test_standard_iva_15_maps_to_codigo_4(self):
        """Standard IVA 15% → codigoPorcentaje=4 in both detalle and totalConImpuestos."""
        root = self._xml()
        # Check in detalle impuesto
        impuesto = root.find(".//detalles/detalle/impuestos/impuesto")
        self.assertIsNotNone(impuesto)
        self.assertEqual(impuesto.find("codigoPorcentaje").text, "4")
        # Check in totalConImpuestos
        ti = root.find(".//totalConImpuestos/totalImpuesto")
        self.assertIsNotNone(ti)
        self.assertEqual(ti.find("codigoPorcentaje").text, "4")

    def test_zero_rated_maps_to_codigo_0(self):
        """Zero-rated line → codigoPorcentaje=0."""
        zero_product = Product.objects.create(
            company=self.company,
            name="Zero Widget",
            sku="ZR-001",
            tax_type="zero_rated",
            price=Decimal("5.00"),
            cost=Decimal("2.00"),
            stock_quantity=50,
        )
        # Add a second line with zero-rated product
        zero_line = InvoiceLine.objects.create(
            invoice=self.invoice,
            product=zero_product,
            quantity=2,
            unit_price=Decimal("5.00"),
            subtotal=Decimal("10.00"),
            tax_type="zero_rated",
            tax_rate_applied=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
        )
        root = self._xml()
        # Find impuesto for zero-rated line by matching codigoPorcentaje=0
        impuestos = root.findall(".//detalles/detalle/impuestos/impuesto")
        codes = [imp.find("codigoPorcentaje").text for imp in impuestos if imp.find("codigoPorcentaje") is not None]
        self.assertIn("0", codes, f"codigoPorcentaje=0 not found; found: {codes}")

    def test_exempt_maps_to_codigo_7(self):
        """Exempt line → codigoPorcentaje=7."""
        exempt_product = Product.objects.create(
            company=self.company,
            name="Exempt Widget",
            sku="EX-001",
            tax_type="exempt",
            price=Decimal("8.00"),
            cost=Decimal("3.00"),
            stock_quantity=30,
        )
        InvoiceLine.objects.create(
            invoice=self.invoice,
            product=exempt_product,
            quantity=1,
            unit_price=Decimal("8.00"),
            subtotal=Decimal("8.00"),
            tax_type="exempt",
            tax_rate_applied=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
        )
        root = self._xml()
        impuestos = root.findall(".//detalles/detalle/impuestos/impuesto")
        codes = [imp.find("codigoPorcentaje").text for imp in impuestos if imp.find("codigoPorcentaje") is not None]
        self.assertIn("7", codes, f"codigoPorcentaje=7 not found; found: {codes}")

    def test_missing_sri_details_raises_value_error(self):
        """Missing EcuadorianInvoiceDetails raises ValueError."""
        from .xml_generator import generate_sri_xml
        bare_invoice = Invoice.objects.create(
            company=self.company,
            client=self.client_obj,
            status="draft",
            date=datetime.date(2026, 1, 15),
            sequential=3,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("10.00"),
            subtotal_standard=Decimal("10.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("1.50"),
            total_amount=Decimal("11.50"),
        )
        InvoiceLine.objects.create(
            invoice=bare_invoice,
            product=self.product,
            quantity=1,
            unit_price=Decimal("10.00"),
            subtotal=Decimal("10.00"),
            tax_type="standard",
            tax_rate_applied=Decimal("15.00"),
            discount_amount=Decimal("0.00"),
        )
        # No EcuadorianInvoiceDetails created — must raise
        with self.assertRaises(ValueError) as ctx:
            generate_sri_xml(bare_invoice.id)
        self.assertIn("EcuadorianInvoiceDetails", str(ctx.exception))

    def test_invalid_access_key_raises_value_error(self):
        """access_key='bad-key' raises ValueError."""
        from .xml_generator import generate_sri_xml
        self.sri_details.access_key = "bad-key"
        self.sri_details.save()
        with self.assertRaises(ValueError) as ctx:
            generate_sri_xml(self.invoice.id)
        self.assertIn("access_key", str(ctx.exception))

    def test_product_null_sku_uses_name_fallback(self):
        """Product with sku=None uses product name (up to 25 chars) as codigoPrincipal."""
        no_sku_product = Product.objects.create(
            company=self.company,
            name="NoSkuProduct",
            sku=None,
            tax_type="standard",
            price=Decimal("20.00"),
            cost=Decimal("10.00"),
            stock_quantity=10,
        )
        # Replace existing line with no-sku product
        self.line.delete()
        InvoiceLine.objects.create(
            invoice=self.invoice,
            product=no_sku_product,
            quantity=5,
            unit_price=Decimal("20.00"),
            subtotal=Decimal("100.00"),
            tax_type="standard",
            tax_rate_applied=Decimal("15.00"),
            discount_amount=Decimal("0.00"),
        )
        root = self._xml()
        codigo = self._text(root, "codigoPrincipal")
        self.assertIsNotNone(codigo)
        self.assertEqual(codigo, "NoSkuProduct")

    def test_xml_validates_against_xsd(self):
        """XSD validation test — skips if lxml not installed or XSD not present."""
        import os
        try:
            from lxml import etree as lxml_etree
        except ImportError:
            self.skipTest("lxml not installed")

        xsd_path = os.path.join(
            os.path.dirname(__file__),
            "..",
            "..",
            "docs",
            "compliance",
            "ecuador",
            "sri",
            "sources",
            "XML y XSD Factura",
            "factura_V1.1.0.xsd",
        )
        xsd_path = os.path.normpath(xsd_path)
        if not os.path.exists(xsd_path):
            self.skipTest(f"XSD not found at {xsd_path}")

        from .xml_generator import generate_sri_xml
        xml_str = generate_sri_xml(self.invoice.id)

        # The XSD imports xmldsig which we skip for unsigned output.
        # Parse the XML and validate against the schema, ignoring ds:Signature
        # since it is optional (minOccurs="0") and unsigned XML omits it.
        try:
            xml_doc = lxml_etree.fromstring(xml_str.encode("utf-8"))
            # Pass path string (not file object) so lxml resolves the relative
            # xmldsig-core-schema.xsd import using the XSD's directory as base URI.
            xsd_doc = lxml_etree.parse(xsd_path)
            schema = lxml_etree.XMLSchema(xsd_doc)
            errors = []
            schema.validate(xml_doc)
            errors = schema.error_log
            # Filter out xmldsig import errors (not relevant for unsigned output)
            real_errors = [e for e in errors if "xmldsig" not in str(e.message)]
            self.assertEqual(
                len(real_errors), 0,
                f"XSD validation errors:\n" + "\n".join(str(e) for e in real_errors),
            )
        except lxml_etree.XMLSchemaParseError as e:
            # XSD itself couldn't be loaded (e.g., missing xmldsig import)
            self.skipTest(f"XSD could not be loaded (xmldsig dependency missing): {e}")


# ── T-09C: claveAcceso generator tests ───────────────────────────────────────

class AccessKeyGeneratorTests(TestCase):
    """
    Tests for _modulo11, generate_numeric_code, generate_access_key, and
    the integration with post_invoice_transaction (auto-create SRI details).
    """

    def setUp(self):
        # Company with a valid 13-digit RUC
        self.company = Company.objects.create(
            name="Test Company SA",
            ruc="1790012345001",
            address="Av. Test 123, Quito",
            tax_rate=Decimal("15.00"),
        )
        seed_accounts(self.company)

        self.client_obj = Client.objects.create(
            company=self.company,
            name="Test Client",
            identifier_type="ruc",
            identifier_number="0992345678001",
        )
        self.product = Product.objects.create(
            company=self.company,
            name="Widget",
            sku="SKU-001",
            tax_type="standard",
            price=Decimal("10.00"),
            cost=Decimal("5.00"),
            stock_quantity=100,
        )
        # Invoice for pure unit tests — sequential=99 to avoid collision with
        # integration tests that call post_invoice_transaction (which uses sequential=1, 2, ...).
        self.invoice = Invoice.objects.create(
            company=self.company,
            client=self.client_obj,
            status="issued",
            date=datetime.date(2026, 1, 15),
            sequential=99,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("100.00"),
            subtotal_standard=Decimal("100.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("15.00"),
            total_amount=Decimal("115.00"),
        )
        InvoiceLine.objects.create(
            invoice=self.invoice,
            product=self.product,
            quantity=10,
            unit_price=Decimal("10.00"),
            subtotal=Decimal("100.00"),
            tax_type="standard",
            tax_rate_applied=Decimal("15.00"),
            discount_amount=Decimal("0.00"),
        )
        # EcuadorianInvoiceDetails for pure unit tests — access_key is a dummy 49-digit string
        self.sri_details = EcuadorianInvoiceDetails.objects.create(
            invoice=self.invoice,
            access_key="1" * 49,
            environment="PRUEBAS",
            emission_type="1",
            establishment="001",
            emission_point="001",
            document_type="01",
            numeric_code="",
        )

    # ── _modulo11 unit tests ──────────────────────────────────────────────────

    def test_modulo11_known_example(self):
        """
        _modulo11 with a known 48-digit input must return a single digit character.
        We also verify the round-trip: appending the digit to the prefix and re-running
        modulo-11 over the first 48 chars yields the same digit (determinism check).
        """
        digits = "0" * 40 + "41261533"
        result = _modulo11(digits)
        self.assertTrue(result.isdigit(), f"Check digit must be a digit, got: {result!r}")
        self.assertEqual(len(result), 1)
        # Determinism: calling again with the same input must return the same value
        self.assertEqual(_modulo11(digits), result)

    def test_modulo11_result_11_returns_0(self):
        """
        All-zeros 48-digit string: sum=0, 0%11=0, 11-0=11 → special case → '0'.
        """
        digits = "0" * 48
        result = _modulo11(digits)
        self.assertEqual(result, "0")

    def test_modulo11_result_10_returns_1(self):
        """
        Position 47 (rightmost) has weight 2. digit=6 → 6*2=12, 12%11=1, 11-1=10 → '1'.
        """
        digits = "0" * 47 + "6"
        result = _modulo11(digits)
        self.assertEqual(result, "1")

    def test_modulo11_rejects_wrong_length(self):
        with self.assertRaises(ValueError):
            _modulo11("123456")

    def test_modulo11_rejects_non_digits(self):
        with self.assertRaises(ValueError):
            _modulo11("a" * 48)

    # ── generate_numeric_code unit tests ─────────────────────────────────────

    def test_generate_numeric_code_is_8_digits(self):
        code = generate_numeric_code()
        self.assertEqual(len(code), 8)
        self.assertTrue(code.isdigit())

    def test_generate_numeric_code_is_string(self):
        self.assertIsInstance(generate_numeric_code(), str)

    # ── generate_access_key unit tests ───────────────────────────────────────

    def test_generate_access_key_length(self):
        key = generate_access_key(self.invoice, self.sri_details)
        self.assertEqual(len(key), 49)

    def test_generate_access_key_all_digits(self):
        key = generate_access_key(self.invoice, self.sri_details)
        self.assertTrue(key.isdigit(), f"claveAcceso must be all digits, got: {key!r}")

    def test_generate_access_key_fecha_emision(self):
        """Positions 0-7: ddmmYYYY from invoice.date."""
        key = generate_access_key(self.invoice, self.sri_details)
        self.assertEqual(key[0:8], self.invoice.date.strftime("%d%m%Y"))

    def test_generate_access_key_tipo_comprobante(self):
        """Positions 8-9: '01' for factura."""
        key = generate_access_key(self.invoice, self.sri_details)
        self.assertEqual(key[8:10], "01")

    def test_generate_access_key_ruc(self):
        """Positions 10-22: company RUC (13 digits)."""
        key = generate_access_key(self.invoice, self.sri_details)
        self.assertEqual(key[10:23], self.company.ruc)

    def test_generate_access_key_ambiente_pruebas(self):
        """Position 23: '1' for PRUEBAS environment."""
        key = generate_access_key(self.invoice, self.sri_details)
        self.assertEqual(key[23], "1")

    def test_generate_access_key_ambiente_produccion(self):
        """Position 23: '2' for PRODUCCION environment."""
        self.sri_details.environment = "PRODUCCION"
        self.sri_details.save()
        key = generate_access_key(self.invoice, self.sri_details)
        self.assertEqual(key[23], "2")

    def test_generate_access_key_serie(self):
        """Positions 24-29: establishment(3) + emission_point(3) = '001001'."""
        key = generate_access_key(self.invoice, self.sri_details)
        self.assertEqual(key[24:30], "001001")

    def test_generate_access_key_secuencial(self):
        """Positions 30-38: sequential zero-padded to 9 digits."""
        key = generate_access_key(self.invoice, self.sri_details)
        expected = str(self.invoice.sequential).zfill(9)
        self.assertEqual(key[30:39], expected)
        # Also verify a specific known value: set sequential=1 on a local invoice
        self.invoice.sequential = 1
        key2 = generate_access_key(self.invoice, self.sri_details)
        self.assertEqual(key2[30:39], "000000001")

    def test_generate_access_key_check_digit_valid(self):
        """Position 48: the modulo-11 check digit computed over positions 0-47."""
        key = generate_access_key(self.invoice, self.sri_details)
        self.assertEqual(_modulo11(key[:48]), key[48])

    def test_generate_access_key_stores_numeric_code(self):
        """When numeric_code is empty, generate_access_key assigns an 8-digit code."""
        self.sri_details.numeric_code = ""
        key = generate_access_key(self.invoice, self.sri_details)
        self.assertEqual(len(self.sri_details.numeric_code), 8)
        self.assertTrue(self.sri_details.numeric_code.isdigit())
        # The stored code must appear in positions 39-47 of the key
        self.assertEqual(key[39:47], self.sri_details.numeric_code)

    def test_generate_access_key_reuses_stored_numeric_code(self):
        """When numeric_code is already 8 digits, it is reused verbatim."""
        self.sri_details.numeric_code = "12345678"
        key = generate_access_key(self.invoice, self.sri_details)
        self.assertEqual(key[39:47], "12345678")

    def test_generate_access_key_invalid_ruc_raises(self):
        """Company with non-13-digit RUC raises ValueError."""
        self.company.ruc = "123"
        with self.assertRaises(ValueError):
            generate_access_key(self.invoice, self.sri_details)

    def test_generate_access_key_invalid_environment_raises(self):
        """Unknown environment string raises ValueError."""
        self.sri_details.environment = "SANDBOX"
        with self.assertRaises(ValueError):
            generate_access_key(self.invoice, self.sri_details)

    # ── post_invoice_transaction integration tests ────────────────────────────

    def _make_draft(self):
        """Create a fresh draft invoice (no EcuadorianInvoiceDetails) for integration tests."""
        draft = Invoice.objects.create(
            company=self.company,
            client=self.client_obj,
            status="draft",
            date=datetime.date(2026, 1, 15),
            sequential=0,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("100.00"),
            subtotal_standard=Decimal("100.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("15.00"),
            total_amount=Decimal("115.00"),
        )
        InvoiceLine.objects.create(
            invoice=draft,
            product=self.product,
            quantity=5,
            unit_price=Decimal("10.00"),
            subtotal=Decimal("50.00"),
            tax_type="standard",
            tax_rate_applied=Decimal("15.00"),
            discount_amount=Decimal("0.00"),
            cost_at_time_of_sale=Decimal("5.00"),
        )
        return draft

    def test_post_invoice_creates_sri_details(self):
        """post_invoice_transaction must auto-create EcuadorianInvoiceDetails."""
        draft = self._make_draft()
        # Confirm no SRI details before posting
        self.assertFalse(EcuadorianInvoiceDetails.objects.filter(invoice=draft).exists())
        post_invoice_transaction(draft.id)
        self.assertTrue(EcuadorianInvoiceDetails.objects.filter(invoice=draft).exists())

    def test_post_invoice_access_key_is_49_digits(self):
        """After post_invoice_transaction, access_key is exactly 49 numeric digits."""
        draft = self._make_draft()
        post_invoice_transaction(draft.id)
        details = EcuadorianInvoiceDetails.objects.get(invoice=draft)
        self.assertEqual(len(details.access_key), 49)
        self.assertTrue(details.access_key.isdigit())

    def test_post_invoice_does_not_overwrite_existing_key(self):
        """
        If a valid 49-digit access_key already exists, post_invoice_transaction
        must not overwrite it.
        """
        draft = self._make_draft()
        # Use '2'*49 to avoid unique constraint collision with setUp's sri_details ('1'*49)
        valid_key = "2" * 49
        EcuadorianInvoiceDetails.objects.create(
            invoice=draft,
            access_key=valid_key,
            environment="PRUEBAS",
            emission_type="1",
            establishment="001",
            emission_point="001",
            document_type="01",
            numeric_code="12345678",
        )
        post_invoice_transaction(draft.id)
        details = EcuadorianInvoiceDetails.objects.get(invoice=draft)
        self.assertEqual(details.access_key, valid_key)

    def test_xml_generates_after_auto_created_details(self):
        """
        After post_invoice_transaction auto-creates SRI details,
        generate_sri_xml must succeed and return a non-empty string.
        """
        from .xml_generator import generate_sri_xml
        draft = self._make_draft()
        issued = post_invoice_transaction(draft.id)
        xml_str = generate_sri_xml(issued.id)
        self.assertIsNotNone(xml_str)
        self.assertIsInstance(xml_str, str)
        self.assertGreater(len(xml_str), 0)
        # The generated access_key must appear in the XML
        details = EcuadorianInvoiceDetails.objects.get(invoice=issued)
        self.assertIn(details.access_key, xml_str)


# ── XML download endpoint tests ───────────────────────────────────────────────

class XmlDownloadEndpointTests(TestCase):
    """
    Tests for GET /api/invoices/<id>/xml/
    Covers: auth, tenant isolation, status guard, response headers, encoding.
    """

    def setUp(self):
        self.company = Company.objects.create(
            name="Test Company SA",
            ruc="1790012345001",
            address="Av. Test 123, Quito",
            tax_rate=Decimal("15.00"),
        )
        seed_accounts(self.company)
        self.user = make_user(self.company, "xmluser", role="staff")
        self.api = auth_client(self.user)

        self.client_obj = make_client(self.company)
        self.product = make_product(self.company)

        # Issued invoice with SRI details
        self.issued = Invoice.objects.create(
            company=self.company,
            client=self.client_obj,
            status="issued",
            date=datetime.date(2026, 1, 15),
            sequential=1,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("100.00"),
            subtotal_standard=Decimal("100.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("15.00"),
            total_amount=Decimal("115.00"),
        )
        InvoiceLine.objects.create(
            invoice=self.issued,
            product=self.product,
            quantity=10,
            unit_price=Decimal("10.00"),
            subtotal=Decimal("100.00"),
            tax_type="standard",
            tax_rate_applied=Decimal("15.00"),
            discount_amount=Decimal("0.00"),
        )
        EcuadorianInvoiceDetails.objects.create(
            invoice=self.issued,
            access_key="1" * 49,
            environment="PRUEBAS",
            emission_type="1",
            establishment="001",
            emission_point="001",
            document_type="01",
        )

    def _url(self, invoice_id):
        return f"/api/invoices/{invoice_id}/xml/"

    # --- Auth ---

    def test_unauthenticated_returns_401(self):
        c = APIClient()
        resp = c.get(self._url(self.issued.id))
        self.assertEqual(resp.status_code, 401)

    # --- Tenant isolation ---

    def test_cross_company_invoice_returns_404(self):
        other_company = Company.objects.create(
            name="Other Co",
            ruc="9990000000001",
            tax_rate=Decimal("15.00"),
        )
        other_invoice = Invoice.objects.create(
            company=other_company,
            status="issued",
            date=datetime.date(2026, 1, 15),
            sequential=1,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("100.00"),
            subtotal_standard=Decimal("100.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("15.00"),
            total_amount=Decimal("115.00"),
        )
        resp = self.api.get(self._url(other_invoice.id))
        self.assertEqual(resp.status_code, 404)

    # --- Status guard ---

    def test_draft_invoice_returns_400(self):
        draft = Invoice.objects.create(
            company=self.company,
            client=self.client_obj,
            status="draft",
            date=datetime.date(2026, 1, 15),
            sequential=2,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("0.00"),
            subtotal_standard=Decimal("0.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("0.00"),
            total_amount=Decimal("0.00"),
        )
        resp = self.api.get(self._url(draft.id))
        self.assertEqual(resp.status_code, 400)
        self.assertIn("error", resp.json())

    def test_cancelled_invoice_returns_400(self):
        cancelled = Invoice.objects.create(
            company=self.company,
            client=self.client_obj,
            status="cancelled",
            date=datetime.date(2026, 1, 15),
            sequential=3,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("0.00"),
            subtotal_standard=Decimal("0.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("0.00"),
            total_amount=Decimal("0.00"),
        )
        resp = self.api.get(self._url(cancelled.id))
        self.assertEqual(resp.status_code, 400)
        self.assertIn("error", resp.json())

    # --- Happy path ---

    def test_issued_invoice_returns_200_xml(self):
        resp = self.api.get(self._url(self.issued.id))
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"<factura", resp.content)

    def test_paid_invoice_returns_200_xml(self):
        paid = Invoice.objects.create(
            company=self.company,
            client=self.client_obj,
            status="paid",
            date=datetime.date(2026, 1, 15),
            sequential=4,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("100.00"),
            subtotal_standard=Decimal("100.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("15.00"),
            total_amount=Decimal("115.00"),
        )
        InvoiceLine.objects.create(
            invoice=paid,
            product=self.product,
            quantity=5,
            unit_price=Decimal("20.00"),
            subtotal=Decimal("100.00"),
            tax_type="standard",
            tax_rate_applied=Decimal("15.00"),
            discount_amount=Decimal("0.00"),
        )
        EcuadorianInvoiceDetails.objects.create(
            invoice=paid,
            access_key="3" * 49,
            environment="PRUEBAS",
            emission_type="1",
            establishment="001",
            emission_point="001",
            document_type="01",
        )
        resp = self.api.get(self._url(paid.id))
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"<factura", resp.content)

    # --- Response headers ---

    def test_content_type_is_xml(self):
        resp = self.api.get(self._url(self.issued.id))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("application/xml", resp.get("Content-Type", ""))

    def test_content_disposition_filename(self):
        resp = self.api.get(self._url(self.issued.id))
        self.assertEqual(resp.status_code, 200)
        disposition = resp.get("Content-Disposition", "")
        # Invoice number: 001-001-000000001
        self.assertIn("001-001-000000001.xml", disposition)
        self.assertIn("attachment", disposition)

    # --- Error handling ---

    def test_valueerror_from_generator_returns_400(self):
        # Remove SRI details to force ValueError from _validate()
        from .models import EcuadorianInvoiceDetails
        EcuadorianInvoiceDetails.objects.filter(invoice=self.issued).delete()
        resp = self.api.get(self._url(self.issued.id))
        self.assertEqual(resp.status_code, 400)
        self.assertIn("error", resp.json())

    def test_invoice_does_not_exist_from_generator_returns_400(self):
        # L-03: generator raises Invoice.DoesNotExist (race: invoice deleted after get_object)
        from unittest.mock import patch
        with patch('invoicing.xml_generator.generate_sri_xml', side_effect=Invoice.DoesNotExist):
            resp = self.api.get(self._url(self.issued.id))
        self.assertEqual(resp.status_code, 400)
        self.assertIn("error", resp.json())


# ── T-09F: Manual SRI Authorization Tracking tests ───────────────────────────

class SRITrackingTests(TestCase):
    """
    Tests for mark_submitted / mark_authorized / mark_rejected endpoints
    and the SRI tracking fields on EcuadorianInvoiceDetails.
    """

    def setUp(self):
        self.company = Company.objects.create(
            name="Test Company SA",
            ruc="1790012345001",
            address="Av. Test 123, Quito",
            tax_rate=Decimal("15.00"),
        )
        seed_accounts(self.company)
        self.user = make_user(self.company, "sriuser", role="staff")
        self.api = auth_client(self.user)

        self.client_obj = make_client(self.company)
        self.product = make_product(self.company)

        # Create and issue a draft invoice via post_invoice_transaction
        draft = Invoice.objects.create(
            company=self.company,
            client=self.client_obj,
            date=datetime.date(2026, 1, 15),
        )
        InvoiceLine.objects.create(
            invoice=draft,
            product=self.product,
            quantity=2,
            unit_price=Decimal("10.00"),
            subtotal=Decimal("20.00"),
            tax_type="standard",
            tax_rate_applied=Decimal("15.00"),
            discount_amount=Decimal("0.00"),
        )
        self.invoice = post_invoice_transaction(draft.id, user=self.user)
        self.details = EcuadorianInvoiceDetails.objects.get(invoice=self.invoice)

    def _url(self, action, invoice=None):
        inv = invoice or self.invoice
        return f"/api/invoices/{inv.id}/{action}/"

    def _post(self, action, data=None, invoice=None):
        return self.api.post(self._url(action, invoice=invoice), data or {}, format='json')

    def _set_sri_status(self, status_value):
        self.details.sri_status = status_value
        self.details.save(update_fields=['sri_status'])

    # ── Model default ────────────────────────────────────────────────────────

    def test_new_issued_invoice_has_sri_status_pending(self):
        self.details.refresh_from_db()
        self.assertEqual(self.details.sri_status, 'pending')

    # ── mark_submitted ───────────────────────────────────────────────────────

    def test_mark_submitted_from_pending_succeeds(self):
        resp = self._post('mark_submitted')
        self.assertEqual(resp.status_code, 200)
        self.details.refresh_from_db()
        self.assertEqual(self.details.sri_status, 'submitted')
        self.assertIsNotNone(self.details.submitted_at)

    def test_mark_submitted_from_rejected_succeeds(self):
        self._set_sri_status('rejected')
        resp = self._post('mark_submitted')
        self.assertEqual(resp.status_code, 200)
        self.details.refresh_from_db()
        self.assertEqual(self.details.sri_status, 'submitted')

    def test_mark_submitted_from_authorized_returns_400(self):
        self._set_sri_status('authorized')
        resp = self._post('mark_submitted')
        self.assertEqual(resp.status_code, 400)

    def test_mark_submitted_from_submitted_returns_400(self):
        self._set_sri_status('submitted')
        resp = self._post('mark_submitted')
        self.assertEqual(resp.status_code, 400)

    def test_mark_submitted_draft_invoice_returns_400(self):
        draft = Invoice.objects.create(
            company=self.company,
            client=self.client_obj,
            date=datetime.date(2026, 1, 15),
            status='draft',
        )
        EcuadorianInvoiceDetails.objects.create(
            invoice=draft,
            access_key='5' * 49,
            environment='PRUEBAS',
            emission_type='1',
            establishment='001',
            emission_point='001',
            document_type='01',
        )
        resp = self._post('mark_submitted', invoice=draft)
        self.assertEqual(resp.status_code, 400)

    def test_mark_submitted_cross_company_returns_404(self):
        other_co = Company.objects.create(
            name="Other Co", ruc="9990000000001", tax_rate=Decimal("15.00"),
        )
        other_inv = Invoice.objects.create(
            company=other_co, date=datetime.date(2026, 1, 15),
            status='issued', sequential=1,
            subtotal=Decimal("0.00"), subtotal_standard=Decimal("0.00"),
            subtotal_zero=Decimal("0.00"), subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"), tax_amount=Decimal("0.00"),
            total_amount=Decimal("0.00"),
        )
        resp = self._post('mark_submitted', invoice=other_inv)
        self.assertEqual(resp.status_code, 404)

    def test_mark_submitted_creates_audit_log(self):
        self._post('mark_submitted')
        self.assertTrue(
            AuditLog.objects.filter(action='invoice.sri_submitted').exists()
        )

    # ── mark_authorized ──────────────────────────────────────────────────────

    def test_mark_authorized_from_submitted_succeeds(self):
        self._set_sri_status('submitted')
        auth_num = '9' * 49
        resp = self._post('mark_authorized', {'authorization_number': auth_num})
        self.assertEqual(resp.status_code, 200)
        self.details.refresh_from_db()
        self.assertEqual(self.details.sri_status, 'authorized')
        self.assertEqual(self.details.sri_authorization_number, auth_num)
        self.assertIsNotNone(self.details.sri_authorization_date)

    def test_mark_authorized_missing_number_returns_400(self):
        self._set_sri_status('submitted')
        resp = self._post('mark_authorized', {'authorization_number': ''})
        self.assertEqual(resp.status_code, 400)

    def test_mark_authorized_invalid_number_format_returns_400(self):
        self._set_sri_status('submitted')
        resp = self._post('mark_authorized', {'authorization_number': 'not-49-digits'})
        self.assertEqual(resp.status_code, 400)

    def test_mark_authorized_from_pending_returns_400(self):
        resp = self._post('mark_authorized', {'authorization_number': '9' * 49})
        self.assertEqual(resp.status_code, 400)

    def test_mark_authorized_cross_company_returns_404(self):
        other_co = Company.objects.create(
            name="Other Co2", ruc="9990000000002", tax_rate=Decimal("15.00"),
        )
        other_inv = Invoice.objects.create(
            company=other_co, date=datetime.date(2026, 1, 15),
            status='issued', sequential=1,
            subtotal=Decimal("0.00"), subtotal_standard=Decimal("0.00"),
            subtotal_zero=Decimal("0.00"), subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"), tax_amount=Decimal("0.00"),
            total_amount=Decimal("0.00"),
        )
        resp = self._post('mark_authorized', {'authorization_number': '9' * 49}, invoice=other_inv)
        self.assertEqual(resp.status_code, 404)

    def test_mark_authorized_creates_audit_log(self):
        self._set_sri_status('submitted')
        self._post('mark_authorized', {'authorization_number': '9' * 49})
        self.assertTrue(
            AuditLog.objects.filter(action='invoice.sri_authorized').exists()
        )

    # ── mark_rejected ────────────────────────────────────────────────────────

    def test_mark_rejected_from_submitted_succeeds(self):
        self._set_sri_status('submitted')
        resp = self._post('mark_rejected', {'rejection_reason': 'FECHA INVALIDA'})
        self.assertEqual(resp.status_code, 200)
        self.details.refresh_from_db()
        self.assertEqual(self.details.sri_status, 'rejected')
        self.assertEqual(self.details.rejection_reason, 'FECHA INVALIDA')

    def test_mark_rejected_missing_reason_returns_400(self):
        self._set_sri_status('submitted')
        resp = self._post('mark_rejected', {'rejection_reason': ''})
        self.assertEqual(resp.status_code, 400)

    def test_mark_rejected_from_pending_returns_400(self):
        resp = self._post('mark_rejected', {'rejection_reason': 'some error'})
        self.assertEqual(resp.status_code, 400)

    def test_mark_rejected_cross_company_returns_404(self):
        other_co = Company.objects.create(
            name="Other Co3", ruc="9990000000003", tax_rate=Decimal("15.00"),
        )
        other_inv = Invoice.objects.create(
            company=other_co, date=datetime.date(2026, 1, 15),
            status='issued', sequential=1,
            subtotal=Decimal("0.00"), subtotal_standard=Decimal("0.00"),
            subtotal_zero=Decimal("0.00"), subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"), tax_amount=Decimal("0.00"),
            total_amount=Decimal("0.00"),
        )
        resp = self._post('mark_rejected', {'rejection_reason': 'err'}, invoice=other_inv)
        self.assertEqual(resp.status_code, 404)

    def test_mark_rejected_creates_audit_log(self):
        self._set_sri_status('submitted')
        self._post('mark_rejected', {'rejection_reason': 'ERROR DE VALIDACION'})
        self.assertTrue(
            AuditLog.objects.filter(action='invoice.sri_rejected').exists()
        )

    # ── Retry flow ───────────────────────────────────────────────────────────

    def test_retry_flow_rejected_to_submitted_to_authorized(self):
        # issue → submit → reject → submit (retry) → authorize
        resp = self._post('mark_submitted')
        self.assertEqual(resp.status_code, 200)

        resp = self._post('mark_rejected', {'rejection_reason': 'RUC INVALIDO'})
        self.assertEqual(resp.status_code, 200)
        self.details.refresh_from_db()
        self.assertEqual(self.details.sri_status, 'rejected')

        resp = self._post('mark_submitted')
        self.assertEqual(resp.status_code, 200)
        self.details.refresh_from_db()
        self.assertEqual(self.details.sri_status, 'submitted')

        auth_num = '1' * 49
        resp = self._post('mark_authorized', {'authorization_number': auth_num})
        self.assertEqual(resp.status_code, 200)
        self.details.refresh_from_db()
        self.assertEqual(self.details.sri_status, 'authorized')
        self.assertEqual(self.details.sri_authorization_number, auth_num)

    # ── Serializer ───────────────────────────────────────────────────────────

    def test_invoice_serializer_exposes_sri_details_block(self):
        resp = self.api.get(f'/api/invoices/{self.invoice.id}/')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn('sri_details', data)
        self.assertIn('sri_status', data['sri_details'])
        self.assertIn('access_key', data['sri_details'])

    def test_invoice_list_serializer_exposes_sri_status(self):
        resp = self.api.get('/api/invoices/')
        self.assertEqual(resp.status_code, 200)
        results = resp.json().get('results', resp.json())
        invoice_data = next(
            (item for item in results if item['id'] == self.invoice.id), None
        )
        self.assertIsNotNone(invoice_data)
        self.assertIn('sri_status', invoice_data)


# ── T-10: PDF Download Endpoint Hardening tests ───────────────────────────────

from unittest.mock import patch, MagicMock


class PdfDownloadEndpointTests(TestCase):
    """
    Tests for GET /api/invoices/<id>/pdf/
    Covers: auth, tenant isolation, status guard, permission (IsAdminOrStaff),
    response headers, filename sanitization, audit log, SRI context, WeasyPrint mock.
    """

    def setUp(self):
        self.company = Company.objects.create(
            name="Test Company SA",
            ruc="1790012345001",
            address="Av. Test 123, Quito",
            tax_rate=Decimal("15.00"),
        )
        seed_accounts(self.company)
        self.user = make_user(self.company, "pdfuser", role="staff")
        self.api = auth_client(self.user)

        self.client_obj = make_client(self.company)
        self.product = make_product(self.company)

        # Issued invoice with SRI details (mirrors XmlDownloadEndpointTests exactly)
        self.issued = Invoice.objects.create(
            company=self.company,
            client=self.client_obj,
            status="issued",
            date=datetime.date(2026, 1, 15),
            sequential=1,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("100.00"),
            subtotal_standard=Decimal("100.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("15.00"),
            total_amount=Decimal("115.00"),
        )
        InvoiceLine.objects.create(
            invoice=self.issued,
            product=self.product,
            quantity=10,
            unit_price=Decimal("10.00"),
            subtotal=Decimal("100.00"),
            tax_type="standard",
            tax_rate_applied=Decimal("15.00"),
            discount_amount=Decimal("0.00"),
        )
        self.sri_details = EcuadorianInvoiceDetails.objects.create(
            invoice=self.issued,
            access_key="1" * 49,
            environment="PRUEBAS",
            emission_type="1",
            establishment="001",
            emission_point="001",
            document_type="01",
        )

        # Mock WeasyPrint so no real PDF rendering occurs in tests
        self.pdf_patcher = patch('documents.renderers.pdf.weasyprint')
        mock_wp = self.pdf_patcher.start()
        mock_wp.HTML.return_value.write_pdf.return_value = b'%PDF-mock'
        self.addCleanup(self.pdf_patcher.stop)

    def _url(self, invoice_id):
        return f"/api/invoices/{invoice_id}/pdf/"

    # --- 1. Auth ---

    def test_unauthenticated_returns_401(self):
        c = APIClient()
        resp = c.get(self._url(self.issued.id))
        self.assertEqual(resp.status_code, 401)

    # --- 2. Tenant isolation ---

    def test_cross_company_invoice_returns_404(self):
        other_company = Company.objects.create(
            name="Other Co",
            ruc="9990000000001",
            tax_rate=Decimal("15.00"),
        )
        other_invoice = Invoice.objects.create(
            company=other_company,
            status="issued",
            date=datetime.date(2026, 1, 15),
            sequential=1,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("100.00"),
            subtotal_standard=Decimal("100.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("15.00"),
            total_amount=Decimal("115.00"),
        )
        resp = self.api.get(self._url(other_invoice.id))
        self.assertEqual(resp.status_code, 404)

    # --- 3. Happy path: issued ---

    def test_issued_invoice_returns_200_pdf(self):
        resp = self.api.get(self._url(self.issued.id))
        self.assertEqual(resp.status_code, 200)

    # --- 4. Happy path: paid ---

    def test_paid_invoice_returns_200_pdf(self):
        paid = Invoice.objects.create(
            company=self.company,
            client=self.client_obj,
            status="paid",
            date=datetime.date(2026, 1, 15),
            sequential=2,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("100.00"),
            subtotal_standard=Decimal("100.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("15.00"),
            total_amount=Decimal("115.00"),
        )
        InvoiceLine.objects.create(
            invoice=paid,
            product=self.product,
            quantity=5,
            unit_price=Decimal("20.00"),
            subtotal=Decimal("100.00"),
            tax_type="standard",
            tax_rate_applied=Decimal("15.00"),
            discount_amount=Decimal("0.00"),
        )
        EcuadorianInvoiceDetails.objects.create(
            invoice=paid,
            access_key="2" * 49,
            environment="PRUEBAS",
            emission_type="1",
            establishment="001",
            emission_point="001",
            document_type="01",
        )
        resp = self.api.get(self._url(paid.id))
        self.assertEqual(resp.status_code, 200)

    # --- 5. Status guard: draft ---

    def test_draft_invoice_returns_400(self):
        draft = Invoice.objects.create(
            company=self.company,
            client=self.client_obj,
            status="draft",
            date=datetime.date(2026, 1, 15),
            sequential=3,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("0.00"),
            subtotal_standard=Decimal("0.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("0.00"),
            total_amount=Decimal("0.00"),
        )
        resp = self.api.get(self._url(draft.id))
        self.assertEqual(resp.status_code, 400)
        self.assertIn("error", resp.json())

    # --- 6. Status guard: cancelled ---

    def test_cancelled_invoice_returns_400(self):
        cancelled = Invoice.objects.create(
            company=self.company,
            client=self.client_obj,
            status="cancelled",
            date=datetime.date(2026, 1, 15),
            sequential=4,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("0.00"),
            subtotal_standard=Decimal("0.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("0.00"),
            total_amount=Decimal("0.00"),
        )
        resp = self.api.get(self._url(cancelled.id))
        self.assertEqual(resp.status_code, 400)
        self.assertIn("error", resp.json())

    # --- 7. Content-Type ---

    def test_content_type_is_pdf(self):
        resp = self.api.get(self._url(self.issued.id))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("application/pdf", resp.get("Content-Type", ""))

    # --- 8. Content-Disposition ---

    def test_content_disposition_attachment(self):
        resp = self.api.get(self._url(self.issued.id))
        self.assertEqual(resp.status_code, 200)
        disposition = resp.get("Content-Disposition", "")
        self.assertIn("attachment", disposition)
        self.assertIn("factura_", disposition)

    # --- 9. Filename sanitization (CRLF injection) ---

    def test_content_disposition_filename_no_header_injection(self):
        # Patch invoice_number to contain CRLF injection characters
        with patch.object(
            type(self.issued),
            'invoice_number',
            new_callable=lambda: property(lambda self: '001-001-000000001\r\nX-Injected: evil'),
        ):
            resp = self.api.get(self._url(self.issued.id))
        # Even if rendering fails, the header must not contain CRLF
        disposition = resp.get("Content-Disposition", "")
        self.assertNotIn('\r', disposition)
        self.assertNotIn('\n', disposition)

    # --- 10. Permission: accountant cannot download ---

    def test_accountant_cannot_download_pdf(self):
        accountant = make_user(self.company, "pdfacc", role="accountant")
        resp = auth_client(accountant).get(self._url(self.issued.id))
        self.assertEqual(resp.status_code, 403)

    # --- 11. PDF content ---

    def test_pdf_contains_mock_bytes(self):
        resp = self.api.get(self._url(self.issued.id))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.content, b'%PDF-mock')

    # --- 12. Audit log ---

    def test_audit_log_created_on_pdf_download(self):
        self.api.get(self._url(self.issued.id))
        log = AuditLog.objects.filter(
            action='invoice.pdf_downloaded',
            object_id=self.issued.id,
        ).first()
        self.assertIsNotNone(log)
        self.assertEqual(log.company, self.company)

    # --- 13. SRI authorized invoice renders without crash ---

    def test_pdf_with_sri_authorized_invoice(self):
        self.sri_details.sri_status = 'authorized'
        self.sri_details.sri_authorization_number = '9' * 49
        self.sri_details.save()
        resp = self.api.get(self._url(self.issued.id))
        self.assertEqual(resp.status_code, 200)

    # --- 14. WeasyPrint OSError propagates (returns 500) ---

    def test_weasyprint_oserror_propagates(self):
        # Stop the setUp patcher so we can install a new one that raises OSError.
        # Use raise_request_exception=False so Django returns 500 instead of re-raising.
        self.pdf_patcher.stop()
        try:
            error_client = APIClient(raise_request_exception=False)
            error_client.force_authenticate(user=self.user)
            with patch('documents.renderers.pdf.weasyprint') as mock_wp:
                mock_wp.HTML.return_value.write_pdf.side_effect = OSError("font error")
                resp = error_client.get(self._url(self.issued.id))
            self.assertEqual(resp.status_code, 500)
        finally:
            # Restart the original patcher so addCleanup can stop it without error
            self.pdf_patcher.start()

    # --- 15. No SRI details still renders ---

    def test_no_sri_details_still_renders(self):
        EcuadorianInvoiceDetails.objects.filter(invoice=self.issued).delete()
        resp = self.api.get(self._url(self.issued.id))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.content, b'%PDF-mock')

    # --- 16. Admin happy path ---

    def test_admin_can_download_pdf(self):
        admin = make_user(self.company, "pdfadmin", role="admin")
        resp = auth_client(admin).get(self._url(self.issued.id))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("application/pdf", resp.get("Content-Type", ""))


# ── T-13A: EcuadorComplianceProfile services integration tests ────────────────

from core.models import EcuadorComplianceProfile


class InvoiceServicesProfileIntegrationTests(TestCase):
    """
    Tests that post_invoice_transaction reads profile values when a profile
    exists, and falls back to invoice defaults when no profile is configured.
    """

    def setUp(self):
        self.company = Company.objects.create(
            name="Profile Integration Co",
            ruc="1790012345001",
            address="Av. Test 123, Quito",
            tax_rate=Decimal("15.00"),
        )
        seed_accounts(self.company)
        self.client_obj = make_client(self.company)
        self.product = make_product(self.company, price="10.00", cost="5.00", stock=50)

    def _issue_invoice(self):
        """Create a fresh draft invoice and issue it via post_invoice_transaction."""
        draft = make_draft_invoice(self.company, self.client_obj, [(self.product, 1)])
        return post_invoice_transaction(draft.id)

    def test_services_uses_profile_environment(self):
        """When profile has sri_environment=PRODUCCION, EcuadorianInvoiceDetails.environment == PRODUCCION."""
        EcuadorComplianceProfile.objects.create(
            company=self.company,
            sri_environment='PRODUCCION',
        )
        invoice = self._issue_invoice()
        details = EcuadorianInvoiceDetails.objects.get(invoice=invoice)
        self.assertEqual(details.environment, 'PRODUCCION')

    def test_services_fallback_when_no_profile(self):
        """No profile → EcuadorianInvoiceDetails.environment == PRUEBAS."""
        invoice = self._issue_invoice()
        details = EcuadorianInvoiceDetails.objects.get(invoice=invoice)
        self.assertEqual(details.environment, 'PRUEBAS')

    def test_services_uses_profile_establishment(self):
        """When profile has default_establishment=002, EcuadorianInvoiceDetails.establishment == 002."""
        EcuadorComplianceProfile.objects.create(
            company=self.company,
            default_establishment='002',
        )
        invoice = self._issue_invoice()
        details = EcuadorianInvoiceDetails.objects.get(invoice=invoice)
        self.assertEqual(details.establishment, '002')

    def test_services_uses_profile_emission_point(self):
        """When profile has default_emission_point=003, EcuadorianInvoiceDetails.emission_point == 003."""
        EcuadorComplianceProfile.objects.create(
            company=self.company,
            default_emission_point='003',
        )
        invoice = self._issue_invoice()
        details = EcuadorianInvoiceDetails.objects.get(invoice=invoice)
        self.assertEqual(details.emission_point, '003')


# ── T-13A: XmlGenerator profile integration tests ────────────────────────────

class XmlGeneratorProfileIntegrationTests(TestCase):
    """
    Tests that generate_sri_xml() uses EcuadorComplianceProfile values
    with safe fallbacks when no profile exists.
    """

    def setUp(self):
        self.company = Company.objects.create(
            name="XML Profile Co",
            ruc="1790085783001",
            address="Av. Original 456",
            tax_rate=Decimal("15.00"),
        )
        self.client_obj = Client.objects.create(
            company=self.company,
            name="Test Client",
            identifier_type="ruc",
            identifier_number="0992345678001",
        )
        self.product = Product.objects.create(
            company=self.company,
            name="Widget",
            sku="SKU-001",
            tax_type="standard",
            price=Decimal("10.00"),
            cost=Decimal("5.00"),
            stock_quantity=100,
        )
        self.invoice = Invoice.objects.create(
            company=self.company,
            client=self.client_obj,
            status="issued",
            date=datetime.date(2026, 1, 15),
            sequential=1,
            establishment="001",
            emission_point="001",
            payment_method="cash",
            subtotal=Decimal("100.00"),
            subtotal_standard=Decimal("100.00"),
            subtotal_zero=Decimal("0.00"),
            subtotal_exempt=Decimal("0.00"),
            discount_amount=Decimal("0.00"),
            tax_amount=Decimal("15.00"),
            total_amount=Decimal("115.00"),
        )
        InvoiceLine.objects.create(
            invoice=self.invoice,
            product=self.product,
            quantity=10,
            unit_price=Decimal("10.00"),
            subtotal=Decimal("100.00"),
            tax_type="standard",
            tax_rate_applied=Decimal("15.00"),
            discount_amount=Decimal("0.00"),
        )
        self.sri_details = EcuadorianInvoiceDetails.objects.create(
            invoice=self.invoice,
            access_key="1" * 49,
            environment="PRUEBAS",
            emission_type="1",
            establishment="001",
            emission_point="001",
            document_type="01",
        )

    def _xml_root(self):
        from invoicing.xml_generator import generate_sri_xml
        xml_str = generate_sri_xml(self.invoice.id)
        return _ET.fromstring(xml_str)

    def _text(self, root, tag):
        el = root.find(".//" + tag)
        return el.text if el is not None else None

    def test_xml_uses_razon_social_sri(self):
        """Profile with razon_social_sri set → <razonSocial> uses it."""
        EcuadorComplianceProfile.objects.create(
            company=self.company,
            razon_social_sri='XYZ S.A.',
        )
        root = self._xml_root()
        self.assertEqual(self._text(root, 'razonSocial'), 'XYZ S.A.')

    def test_xml_fallback_company_name_no_profile(self):
        """No profile → <razonSocial> uses company.name."""
        root = self._xml_root()
        self.assertEqual(self._text(root, 'razonSocial'), self.company.name)

    def test_xml_uses_nombre_comercial(self):
        """Profile with nombre_comercial set → <nombreComercial> uses it."""
        EcuadorComplianceProfile.objects.create(
            company=self.company,
            nombre_comercial='La Paella',
        )
        root = self._xml_root()
        self.assertEqual(self._text(root, 'nombreComercial'), 'La Paella')

    def test_xml_uses_obligado_no(self):
        """Profile with obligado_contabilidad=NO → <obligadoContabilidad>NO.</"""
        EcuadorComplianceProfile.objects.create(
            company=self.company,
            obligado_contabilidad='NO',
        )
        root = self._xml_root()
        self.assertEqual(self._text(root, 'obligadoContabilidad'), 'NO')

    def test_xml_fallback_obligado_si_no_profile(self):
        """No profile → <obligadoContabilidad>SI.</"""
        root = self._xml_root()
        self.assertEqual(self._text(root, 'obligadoContabilidad'), 'SI')

    def test_xml_contribuyente_especial_omitted_when_empty(self):
        """Profile with contribuyente_especial='' → <contribuyenteEspecial> absent."""
        EcuadorComplianceProfile.objects.create(
            company=self.company,
            contribuyente_especial='',
        )
        root = self._xml_root()
        el = root.find('.//contribuyenteEspecial')
        self.assertIsNone(el, '<contribuyenteEspecial> must be absent when empty')

    def test_xml_contribuyente_especial_included_when_set(self):
        """Profile with contribuyente_especial=5368 → <contribuyenteEspecial>5368.</"""
        EcuadorComplianceProfile.objects.create(
            company=self.company,
            contribuyente_especial='5368',
        )
        root = self._xml_root()
        el = root.find('.//contribuyenteEspecial')
        self.assertIsNotNone(el, '<contribuyenteEspecial> must be present when set')
        self.assertEqual(el.text, '5368')

    def test_xml_uses_direccion_matriz_sri(self):
        """Profile with direccion_matriz_sri set → <dirMatriz> uses it."""
        EcuadorComplianceProfile.objects.create(
            company=self.company,
            direccion_matriz_sri='Av. Test 123',
        )
        root = self._xml_root()
        self.assertEqual(self._text(root, 'dirMatriz'), 'Av. Test 123')

    def test_xml_fallback_company_address_no_profile(self):
        """No profile → <dirMatriz> uses company.address."""
        root = self._xml_root()
        self.assertEqual(self._text(root, 'dirMatriz'), self.company.address)

    def test_xml_contribuyente_especial_omitted_when_whitespace_only(self):
        """Profile with contribuyente_especial='   ' → <contribuyenteEspecial> absent."""
        EcuadorComplianceProfile.objects.create(
            company=self.company,
            contribuyente_especial='   ',
        )
        from invoicing.xml_generator import generate_sri_xml
        xml_str = generate_sri_xml(self.invoice.id)
        self.assertNotIn('<contribuyenteEspecial>', xml_str)

    def test_xml_contribuyente_especial_stripped_value_used(self):
        """Profile with contribuyente_especial='  5368  ' → emits stripped value."""
        EcuadorComplianceProfile.objects.create(
            company=self.company,
            contribuyente_especial='  5368  ',
        )
        from invoicing.xml_generator import generate_sri_xml
        xml_str = generate_sri_xml(self.invoice.id)
        self.assertIn('<contribuyenteEspecial>5368</contribuyenteEspecial>', xml_str)
