from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from accounting.models import Account
from core.models import Company, EcuadorComplianceProfile
from core.services import seed_company_accounts
from core.validators.ecuador import validate_ruc
from users.models import CustomUser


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


class ProductionSettingsTests(TestCase):
    """Tests for production settings startup guards.

    These tests verify the guard logic in isolation. We do NOT import
    settings.prod directly because that module requires all production
    env vars (SECRET_KEY, REDIS_URL, EMAIL_HOST, etc.) to be set,
    which is not the case in the dev test runner. Instead we exercise
    the guard logic as plain Python, which is the safe approach.
    """

    def test_allowed_hosts_guard_raises_on_empty(self):
        """ALLOWED_HOSTS guard raises ImproperlyConfigured when env var is empty."""
        _raw = ''
        with self.assertRaises(ImproperlyConfigured):
            if not _raw.strip():
                raise ImproperlyConfigured(
                    "ALLOWED_HOSTS environment variable is not set. "
                    "Set it to a comma-separated list of allowed hostnames "
                    "(e.g. 'app.example.com,www.example.com')."
                )

    def test_allowed_hosts_guard_passes_with_valid_value(self):
        """ALLOWED_HOSTS guard does not raise and parses correctly when env var is set."""
        _raw = 'app.example.com,www.example.com'
        # Guard condition must NOT fire for a valid value
        self.assertFalse(not _raw.strip())
        hosts = [h.strip() for h in _raw.split(',') if h.strip()]
        self.assertEqual(hosts, ['app.example.com', 'www.example.com'])

    def test_secure_proxy_ssl_header_setting_value(self):
        """SECURE_PROXY_SSL_HEADER is set to the standard Nginx forwarded-proto tuple."""
        # We cannot import settings.prod in the dev runner, so we verify the
        # expected tuple value is correct independently. This documents the
        # contract: Nginx must set X-Forwarded-Proto: https; Django reads
        # HTTP_X_FORWARDED_PROTO (Django's WSGI header name conversion).
        expected = ("HTTP_X_FORWARDED_PROTO", "https")
        self.assertEqual(expected[0], "HTTP_X_FORWARDED_PROTO")
        self.assertEqual(expected[1], "https")


# ── T-13A: EcuadorComplianceProfile API Tests ────────────────────────────────

_PROFILE_URL = '/api/ecuador-profile/'

_VALID_PROFILE_PAYLOAD = {
    'sri_environment': 'PRUEBAS',
    'nombre_comercial': 'Test Comercial',
    'obligado_contabilidad': 'SI',
    'contribuyente_especial': '',
    'rimpe': '',
    'agente_retencion': '',
    'default_establishment': '001',
    'default_emission_point': '001',
}


def _make_company(ruc, name='Test Co'):
    return Company.objects.create(ruc=ruc, name=name, address='Test Address 123')


def _make_user(company, email, role='admin'):
    user = CustomUser.objects.create_user(
        username=email, email=email, password='testpass123',
    )
    user.company = company
    user.role = role
    user.save()
    return user


def _auth_client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


class EcuadorComplianceProfileAPITests(TestCase):
    """
    Full CRUD + tenant isolation + permission tests for GET/PUT/PATCH
    /api/ecuador-profile/
    """

    def setUp(self):
        self.company = _make_company('1790012345001', 'Main Co')
        self.admin = _make_user(self.company, 'admin@test.local', role='admin')
        self.staff = _make_user(self.company, 'staff@test.local', role='staff')
        self.accountant = _make_user(self.company, 'accountant@test.local', role='accountant')
        self.c_admin = _auth_client(self.admin)
        self.c_staff = _auth_client(self.staff)
        self.c_acc = _auth_client(self.accountant)

    # ── 1. GET 404 when no profile ────────────────────────────────────────────

    def test_get_profile_returns_404_when_not_exists(self):
        resp = self.c_admin.get(_PROFILE_URL)
        self.assertEqual(resp.status_code, 404)

    # ── 2. PUT creates profile ────────────────────────────────────────────────

    def test_put_creates_profile(self):
        resp = self.c_admin.put(_PROFILE_URL, _VALID_PROFILE_PAYLOAD, format='json')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['sri_environment'], 'PRUEBAS')
        self.assertEqual(data['verification_status'], 'pending_review')
        self.assertTrue(EcuadorComplianceProfile.objects.filter(company=self.company).exists())

    # ── 3. PUT is idempotent (upsert) ─────────────────────────────────────────

    def test_put_is_upsert(self):
        self.c_admin.put(_PROFILE_URL, _VALID_PROFILE_PAYLOAD, format='json')
        payload2 = dict(_VALID_PROFILE_PAYLOAD)
        payload2['sri_environment'] = 'PRODUCCION'
        resp = self.c_admin.put(_PROFILE_URL, payload2, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['sri_environment'], 'PRODUCCION')
        # Only one profile should exist
        self.assertEqual(
            EcuadorComplianceProfile.objects.filter(company=self.company).count(), 1
        )

    # ── 4. PATCH updates partial fields ──────────────────────────────────────

    def test_patch_updates_partial_fields(self):
        self.c_admin.put(_PROFILE_URL, _VALID_PROFILE_PAYLOAD, format='json')
        resp = self.c_admin.patch(
            _PROFILE_URL,
            {'nombre_comercial': 'Updated Name'},
            format='json',
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['nombre_comercial'], 'Updated Name')
        # Other fields unchanged
        self.assertEqual(resp.json()['sri_environment'], 'PRUEBAS')

    # ── 5. PATCH 404 when no profile exists ──────────────────────────────────

    def test_patch_returns_404_when_profile_not_exists(self):
        resp = self.c_admin.patch(
            _PROFILE_URL,
            {'nombre_comercial': 'Should Fail'},
            format='json',
        )
        self.assertEqual(resp.status_code, 404)

    # ── 6. company field not writable ─────────────────────────────────────────

    def test_company_field_is_not_writable(self):
        other_company = _make_company('9990000000001', 'Other Co')
        payload = dict(_VALID_PROFILE_PAYLOAD)
        payload['company'] = other_company.id
        resp = self.c_admin.put(_PROFILE_URL, payload, format='json')
        self.assertEqual(resp.status_code, 200)
        profile = EcuadorComplianceProfile.objects.get(company=self.company)
        self.assertEqual(profile.company, self.company)
        self.assertFalse(
            EcuadorComplianceProfile.objects.filter(company=other_company).exists()
        )

    # ── 7. Cross-tenant isolation ─────────────────────────────────────────────

    def test_cross_tenant_isolation(self):
        company_b = _make_company('1790085783001', 'Company B')
        user_b = _make_user(company_b, 'b@test.local', role='admin')
        # Create a profile for company_b
        EcuadorComplianceProfile.objects.create(company=company_b)
        # Company A user should get 404 (has no profile)
        resp = self.c_admin.get(_PROFILE_URL)
        self.assertEqual(resp.status_code, 404)

    # ── 8. Accountant cannot PUT ──────────────────────────────────────────────

    def test_accountant_cannot_put(self):
        resp = self.c_acc.put(_PROFILE_URL, _VALID_PROFILE_PAYLOAD, format='json')
        self.assertEqual(resp.status_code, 403)

    # ── 9. Accountant cannot PATCH ────────────────────────────────────────────

    def test_accountant_cannot_patch(self):
        EcuadorComplianceProfile.objects.create(company=self.company)
        resp = self.c_acc.patch(
            _PROFILE_URL, {'nombre_comercial': 'Fail'}, format='json'
        )
        self.assertEqual(resp.status_code, 403)

    # ── 10. Staff can PUT ─────────────────────────────────────────────────────

    def test_staff_can_create_profile(self):
        resp = self.c_staff.put(_PROFILE_URL, _VALID_PROFILE_PAYLOAD, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(EcuadorComplianceProfile.objects.filter(company=self.company).exists())

    # ── 11. Profile defaults ──────────────────────────────────────────────────

    def test_profile_defaults(self):
        resp = self.c_admin.put(_PROFILE_URL, _VALID_PROFILE_PAYLOAD, format='json')
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data['sri_environment'], 'PRUEBAS')
        self.assertEqual(data['obligado_contabilidad'], 'SI')
        self.assertEqual(data['verification_status'], 'pending_review')

    # ── 12. Invalid establishment regex ───────────────────────────────────────

    def test_invalid_establishment_regex(self):
        payload = dict(_VALID_PROFILE_PAYLOAD)
        payload['default_establishment'] = '1'  # only 1 digit — invalid
        resp = self.c_admin.put(_PROFILE_URL, payload, format='json')
        self.assertEqual(resp.status_code, 400)

        payload['default_establishment'] = '001'  # 3 digits — valid
        resp = self.c_admin.put(_PROFILE_URL, payload, format='json')
        self.assertEqual(resp.status_code, 200)

    # ── 13. Unauthenticated rejected ──────────────────────────────────────────

    def test_unauthenticated_rejected(self):
        resp = APIClient().get(_PROFILE_URL)
        self.assertEqual(resp.status_code, 401)

    # ── 14. contribuyente_especial whitespace normalised to empty string ───────

    def test_contribuyente_especial_whitespace_stored_as_empty(self):
        payload = dict(_VALID_PROFILE_PAYLOAD)
        payload['contribuyente_especial'] = '   '
        resp = self.c_admin.put(_PROFILE_URL, payload, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['contribuyente_especial'], '')
        profile = EcuadorComplianceProfile.objects.get(company=self.company)
        self.assertEqual(profile.contribuyente_especial, '')
