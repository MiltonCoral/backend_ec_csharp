from decimal import Decimal

from django.conf import settings
from django.core import signing
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from core.models import Company
from .models import CustomUser

# Valid RUCs used across tests:
#   NATURAL_PERSON_RUC  — province 17, type 2, verifier 0, establishment 001
#   NATURAL_PERSON_RUC2 — province 17, type 1, verifier 9, establishment 001
#   LEGAL_ENTITY_RUC    — province 17, type 9, verifier 0, establishment 001
#   PUBLIC_ENTITY_RUC   — province 17, type 6, verifier 3, establishment 001
NATURAL_PERSON_RUC = '1721524880001'
NATURAL_PERSON_RUC2 = '1711057289001'
LEGAL_ENTITY_RUC = '1790012369001'


def make_company(ruc=LEGAL_ENTITY_RUC, name='Acme'):
    return Company.objects.create(ruc=ruc, name=name, tax_rate=Decimal('15.00'))


def make_admin(company, email='admin@test.local'):
    user = CustomUser.objects.create_user(
        username=email, email=email, password='pass123', role='admin',
    )
    user.company = company
    user.save()
    return user


def auth_client(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


class RegistrationTests(TestCase):
    def test_register_happy_path(self):
        res = APIClient().post('/api/auth/register/', {
            'company_name': 'NewCo',
            'company_ruc': NATURAL_PERSON_RUC,
            'owner_name': 'Ana Pérez',
            'owner_email': 'ana@newco.ec',
            'owner_password': 'secure123',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertIn('access', res.data)
        self.assertIn('company', res.data)
        self.assertEqual(res.data['company']['ruc'], NATURAL_PERSON_RUC)

    def test_register_duplicate_ruc_returns_400(self):
        make_company(ruc=NATURAL_PERSON_RUC)
        res = APIClient().post('/api/auth/register/', {
            'company_name': 'DupCo',
            'company_ruc': NATURAL_PERSON_RUC,
            'owner_name': 'Bob',
            'owner_email': 'bob@dup.ec',
            'owner_password': 'secure123',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('RUC is already registered', res.data.get('error', ''))

    def test_register_transaction_rollback_on_user_failure(self):
        """T6: If user creation fails, company is not committed."""
        initial_company_count = Company.objects.count()
        res = APIClient().post('/api/auth/register/', {
            'company_name': 'RollbackCo',
            'company_ruc': NATURAL_PERSON_RUC2,
            'owner_name': 'Fail',
            'owner_email': 'not-an-email',
            'owner_password': 'secure123',
        }, format='json')
        self.assertNotEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Company.objects.count(), initial_company_count)


class ValidateRucTests(TestCase):
    # ── Natural person (third digit 0–5) ─────────────────────────────────────

    def test_natural_person_valid(self):
        # 1721524880001: province 17, type 2, mod-10 verifier = 0 at index 9
        res = APIClient().get(f'/api/auth/validate-ruc/?value={NATURAL_PERSON_RUC}')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data['valid'])

    def test_natural_person_valid_second(self):
        # 1711057289001: province 17, type 1, mod-10 verifier = 9 at index 9
        res = APIClient().get(f'/api/auth/validate-ruc/?value={NATURAL_PERSON_RUC2}')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data['valid'])

    def test_natural_person_invalid_verifier(self):
        # 1234567890124: province 12, type 3; mod-10 gives verifier 7, digit[9]=4
        res = APIClient().get('/api/auth/validate-ruc/?value=1234567890124')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertFalse(res.data['valid'])
        self.assertIn('error', res.data)

    # ── Private legal entity (third digit 9) ─────────────────────────────────

    def test_legal_entity_valid(self):
        # 1790012369001: province 17, type 9; structural validation only (no check digit)
        res = APIClient().get(f'/api/auth/validate-ruc/?value={LEGAL_ENTITY_RUC}')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data['valid'])

    def test_legal_entity_invalid_suffix(self):
        # Private company RUCs must end in 001; 002 fails structural validation
        res = APIClient().get('/api/auth/validate-ruc/?value=1790012369002')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertFalse(res.data['valid'])

    # ── Public entity (third digit 6) ────────────────────────────────────────

    def test_public_entity_valid(self):
        # 1760001550001: province 17, type 6, ends in 0001 — structural validation only
        res = APIClient().get('/api/auth/validate-ruc/?value=1760001550001')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data['valid'])

    def test_public_entity_invalid_suffix(self):
        # Public entity RUCs must end in 0001; 0002 fails structural validation
        res = APIClient().get('/api/auth/validate-ruc/?value=1760001550002')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertFalse(res.data['valid'])

    # ── Invalid input ─────────────────────────────────────────────────────────

    def test_always_returns_200(self):
        res = APIClient().get('/api/auth/validate-ruc/?value=bad')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

    def test_invalid_province_returns_false(self):
        # Province 00 is invalid
        res = APIClient().get('/api/auth/validate-ruc/?value=0090012360001')
        self.assertFalse(res.data['valid'])

    def test_invalid_third_digit_returns_false(self):
        # Third digit 7 is not a valid RUC type
        res = APIClient().get('/api/auth/validate-ruc/?value=1770012360001')
        self.assertFalse(res.data['valid'])


# ── T9: Invitation token expiry ───────────────────────────────────────────────

class InvitationExpiryTest(TestCase):
    def test_expired_invitation_returns_400(self):
        from freezegun import freeze_time

        company = make_company()
        admin = make_admin(company)

        # Create invitation token signed 49 hours ago
        with freeze_time('2026-01-01 10:00:00'):
            token = signing.dumps(
                {'user_id': 999, 'email': 'invited@test.local'},
                key=settings.INVITE_TOKEN_SECRET,
                salt='invite',
            )

        # Create the user so accept-invite can find them
        user = CustomUser.objects.create(
            username='invited@test.local',
            email='invited@test.local',
            id=999,
            is_active=False,
        )
        user.set_unusable_password()
        user.save()

        # Accept invite 49 hours later — should be expired
        with freeze_time('2026-01-03 11:00:00'):
            res = APIClient().post('/api/auth/accept-invite/', {
                'token': token,
                'password': 'newpass1',
            }, format='json')

        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('expired', res.data.get('error', '').lower())


class TeamManagementTests(TestCase):
    def setUp(self):
        self.company = make_company()
        self.admin = make_admin(self.company)
        self.c = auth_client(self.admin)

    def test_list_team_requires_admin(self):
        staff = CustomUser.objects.create_user(
            username='staff1@test.local', email='staff1@test.local',
            password='pass', role='staff',
        )
        staff.company = self.company
        staff.save()
        res = auth_client(staff).get('/api/team/')
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_list_team_as_admin(self):
        res = self.c.get('/api/team/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

    def test_deactivate_self_returns_400(self):
        res = self.c.delete(f'/api/team/{self.admin.id}/')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_deactivate_other_user(self):
        other = CustomUser.objects.create_user(
            username='other@test.local', email='other@test.local',
            password='pass', role='staff',
        )
        other.company = self.company
        other.save()
        res = self.c.delete(f'/api/team/{other.id}/')
        self.assertEqual(res.status_code, status.HTTP_204_NO_CONTENT)
        other.refresh_from_db()
        self.assertFalse(other.is_active)


# ── Throttle test ─────────────────────────────────────────────────────────────

class AuthThrottleTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()

    def tearDown(self):
        from django.core.cache import cache
        cache.clear()

    def test_auth_throttle_applied(self):
        from unittest.mock import patch
        from django.core.cache import cache
        from rest_framework.throttling import SimpleRateThrottle

        test_rates = {
            'auth': '3/minute',
            'anon': '60/minute',
            'user': '1000/hour',
            'validate_ruc': '60/minute',
        }

        with patch.object(SimpleRateThrottle, 'THROTTLE_RATES', test_rates):
            cache.clear()
            client = APIClient()
            for i in range(3):
                res = client.post('/api/token/', {
                    'email': 'nobody@test.local',
                    'password': 'wrongpassword',
                }, format='json')
                self.assertNotEqual(res.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

            res = client.post('/api/token/', {
                'email': 'nobody@test.local',
                'password': 'wrongpassword',
            }, format='json')
            self.assertEqual(res.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
