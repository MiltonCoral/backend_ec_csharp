from datetime import datetime, timedelta
from decimal import Decimal

from django.db.models import Max
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from clients.models import Client
from core.models import Company
from inventory.models import Product
from invoicing.models import Invoice
from users.models import CustomUser


def make_company(ruc, name='Test Co'):
    return Company.objects.create(ruc=ruc, name=name, tax_rate=Decimal('15.00'))


def make_user(company, username):
    user = CustomUser.objects.create_user(
        username=username, email=f'{username}@test.local', password='pass'
    )
    user.company = company
    user.save()
    return user


def auth_client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def make_invoice(company, total_amount, inv_status='issued', backdate_to=None):
    """Create an invoice directly with the given total_amount and status."""
    client_obj, _ = Client.objects.get_or_create(
        company=company,
        identifier_number='1700000000010',
        defaults={'name': 'Test Buyer', 'identifier_type': 'ruc'},
    )
    last_seq = Invoice.objects.filter(company=company).aggregate(m=Max('sequential'))['m']
    sequential = (last_seq if last_seq is not None else -1) + 1
    invoice = Invoice.objects.create(
        company=company,
        client=client_obj,
        date=timezone.localdate(),
        status=inv_status,
        sequential=sequential,
        total_amount=Decimal(str(total_amount)),
        subtotal=Decimal(str(total_amount)),
    )
    if backdate_to is not None:
        Invoice.objects.filter(id=invoice.id).update(
            created_at=timezone.make_aware(
                datetime(backdate_to.year, backdate_to.month, 1)
            )
        )
    return invoice


class DashboardTests(TestCase):
    def setUp(self):
        self.co1 = make_company('1700000000001', 'Co1')
        self.co2 = make_company('1800000000000', 'Co2')
        self.u1 = make_user(self.co1, 'u1')
        self.u2 = make_user(self.co2, 'u2')
        self.c1 = auth_client(self.u1)

    # T1 — AUTH
    def test_dashboard_unauthenticated_returns_401(self):
        res = APIClient().get('/api/dashboard/')
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)

    # T2 — COMPANY ISOLATION
    def test_dashboard_counts_only_own_company(self):
        Product.objects.create(
            company=self.co2, name='Other Product',
            cost=Decimal('1.00'), price=Decimal('2.00'), stock_quantity=1,
        )
        make_invoice(self.co2, 500, 'issued')
        res = self.c1.get('/api/dashboard/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['low_stock_alerts'], [])
        self.assertEqual(res.data['pending_invoices'], 0)
        self.assertEqual(res.data['invoices_this_month'], 0)

    # T3 — SALES ACCURACY (current month only)
    def test_sales_this_month_excludes_prior_months(self):
        today = timezone.localdate()
        last_month = (today.replace(day=1) - timedelta(days=1))
        make_invoice(self.co1, '100.00', 'paid')
        make_invoice(self.co1, '200.00', 'paid')
        make_invoice(self.co1, '500.00', 'paid', backdate_to=last_month)

        res = self.c1.get('/api/dashboard/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(Decimal(str(res.data['sales_this_month'])), Decimal('300.00'))

    # T4 — INVOICES THIS MONTH COUNT
    def test_invoices_this_month_count(self):
        today = timezone.localdate()
        last_month = (today.replace(day=1) - timedelta(days=1))
        # 3 this month for Co1 (mixed statuses)
        make_invoice(self.co1, '10.00', 'draft')
        make_invoice(self.co1, '20.00', 'issued')
        make_invoice(self.co1, '30.00', 'paid')
        # 1 last month for Co1 — must not count
        make_invoice(self.co1, '40.00', 'paid', backdate_to=last_month)
        # 2 this month for Co2 — must not count
        make_invoice(self.co2, '50.00', 'issued')
        make_invoice(self.co2, '60.00', 'paid')

        res = self.c1.get('/api/dashboard/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['invoices_this_month'], 3)

    # T5 — PENDING INVOICES COUNT (status='issued', company-scoped)
    def test_pending_invoices_counts_issued_only(self):
        make_invoice(self.co1, '10.00', 'issued')
        make_invoice(self.co1, '20.00', 'issued')
        make_invoice(self.co1, '30.00', 'paid')
        make_invoice(self.co1, '40.00', 'draft')
        make_invoice(self.co2, '50.00', 'issued')  # different company, must not count

        res = self.c1.get('/api/dashboard/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data['pending_invoices'], 2)

    # T6 — ALL FOUR FIELDS PRESENT
    def test_all_four_response_fields_present(self):
        res = self.c1.get('/api/dashboard/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        for key in ('sales_this_month', 'invoices_this_month', 'pending_invoices', 'low_stock_alerts'):
            self.assertIn(key, res.data)

    # T7 — SALES BY DAY
    def test_dashboard_sales_by_day_includes_all_days(self):
        import calendar
        from decimal import Decimal as D

        today = timezone.localdate()
        days_in_month = calendar.monthrange(today.year, today.month)[1]

        inv1 = make_invoice(self.co1, '100.00', 'paid')
        inv2 = make_invoice(self.co1, '250.00', 'paid')

        # Move inv2 to a different day if possible (day 2 or today, whichever differs)
        day2 = today.replace(day=min(2, days_in_month))
        if day2 != today:
            Invoice.objects.filter(id=inv2.id).update(
                created_at=timezone.make_aware(
                    __import__('datetime').datetime(today.year, today.month, day2.day)
                )
            )

        res = self.c1.get('/api/dashboard/')
        self.assertEqual(res.status_code, 200)

        by_day = res.data['sales_by_day']
        self.assertEqual(len(by_day), days_in_month)

        # All entries have the right shape
        for entry in by_day:
            self.assertIn('day', entry)
            self.assertIn('total', entry)

        # Days with no sales show 0.00
        zero_days = [e for e in by_day if e['total'] == '0.00']
        self.assertTrue(len(zero_days) < days_in_month)

        # Total across all days equals sum of both invoices
        grand_total = sum(D(e['total']) for e in by_day)
        self.assertEqual(grand_total, D('350.00'))

    # T8 — INVOICE STATUS BREAKDOWN
    def test_dashboard_invoice_status_breakdown(self):
        make_invoice(self.co1, '10.00', 'draft')
        make_invoice(self.co1, '20.00', 'issued')
        make_invoice(self.co1, '30.00', 'issued')
        make_invoice(self.co1, '40.00', 'paid')
        make_invoice(self.co1, '50.00', 'paid')
        make_invoice(self.co1, '60.00', 'paid')
        # Company B invoice must not appear
        make_invoice(self.co2, '70.00', 'paid')

        res = self.c1.get('/api/dashboard/')
        self.assertEqual(res.status_code, 200)

        bd = res.data['invoice_status_breakdown']
        self.assertEqual(bd['draft'], 1)
        self.assertEqual(bd['issued'], 2)
        self.assertEqual(bd['paid'], 3)
        self.assertEqual(bd['cancelled'], 0)
