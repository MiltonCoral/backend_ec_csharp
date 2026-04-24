from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from accounting.models import Account
from core.models import Company
from core.services import seed_company_accounts
from core.validators.ecuador import validate_ruc


class SeedMvpTests(TestCase):
    def test_seed_mvp_is_idempotent_and_valid(self):
        call_command('seed_mvp')
        call_command('seed_mvp')  # second run must not raise
        company = Company.objects.get(ruc='1790012369001')
        company.full_clean()  # must not raise ValidationError


class RegistrationAccountSeedingTests(TestCase):
    REQUIRED_CODES = {'1.1.1', '1.1.2', '2.1.3', '4.1.1', '5.1.1'}

    def test_registration_seeds_chart_of_accounts(self):
        res = APIClient().post('/api/auth/register/', {
            'company_name': 'SeedTestCo',
            'company_ruc': '1721524880001',
            'owner_name': 'Ana Seed',
            'owner_email': 'ana@seedtest.ec',
            'owner_password': 'secure123',
        }, format='json')
        self.assertEqual(res.status_code, 201)
        company = Company.objects.get(ruc='1721524880001')
        codes = set(Account.objects.filter(company=company).values_list('code', flat=True))
        self.assertEqual(codes, self.REQUIRED_CODES)
        self.assertEqual(Account.objects.filter(company=company).count(), 5)

    def test_seed_chart_of_accounts_is_idempotent(self):
        company = Company.objects.create(ruc='1790085783001', name='IdempotentCo', tax_rate='15.00')
        seed_company_accounts(company)
        seed_company_accounts(company)
        self.assertEqual(Account.objects.filter(company=company).count(), 5)


class ValidateRucUnitTests(TestCase):
    # ── Natural person — valid ────────────────────────────────────────────────

    def test_ruc_natural_person_valid_1(self):
        # CEO demo RUC; province 17, type 2, mod-10 passes
        validate_ruc('1721524880001')  # must not raise

    def test_ruc_natural_person_valid_2(self):
        # CEO demo RUC; province 17, type 1, mod-10 passes
        validate_ruc('1711057289001')  # must not raise

    # ── Private company — valid (structural only, no check digit) ─────────────

    def test_ruc_private_company_valid_1(self):
        validate_ruc('1790085783001')  # must not raise

    def test_ruc_private_company_valid_2(self):
        validate_ruc('1790011674001')  # must not raise

    # ── Public entity — valid (structural only, no check digit) ──────────────

    def test_ruc_public_entity_valid(self):
        # Province 17, type 6, ends in 0001
        validate_ruc('1760001550001')  # must not raise

    # ── Invalid cases ─────────────────────────────────────────────────────────

    def test_ruc_invalid_province_code(self):
        # Province 99 is out of range (max 24)
        with self.assertRaises(ValidationError):
            validate_ruc('9990000000001')

    def test_ruc_private_company_invalid_suffix(self):
        # Private company RUC must end in 001, not 002
        with self.assertRaises(ValidationError):
            validate_ruc('1790012369002')

    def test_ruc_natural_person_invalid_suffix_000(self):
        # Suffix 000 is explicitly forbidden
        with self.assertRaises(ValidationError):
            validate_ruc('1700000000000')

    def test_ruc_natural_person_invalid_checksum(self):
        # Natural person with invalid suffix (not 001) — rejected structurally
        with self.assertRaises(ValidationError):
            validate_ruc('1721524880002')
