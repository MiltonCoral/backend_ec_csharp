from decimal import Decimal

from django.conf import settings
from django.core import signing
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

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


# ── T01: Logout endpoint ──────────────────────────────────────────────────────

class LogoutViewTests(TestCase):
    """
    Tests for POST /api/auth/logout/

    The logout endpoint must be idempotent: no cookie, already-blacklisted
    token, or garbage token value must all return HTTP 200. Only a valid
    outstanding refresh token results in a blacklist entry.
    """

    def setUp(self):
        self.company = make_company()
        self.user = make_admin(self.company)
        self.client = APIClient()

    def _get_refresh_token(self):
        """Return a valid RefreshToken for self.user."""
        return RefreshToken.for_user(self.user)

    def _client_with_cookie(self, refresh_token_str):
        """Return an APIClient with the refresh cookie pre-set."""
        client = APIClient()
        client.cookies['refresh_token'] = refresh_token_str
        return client

    # ── 1. Valid cookie → 200 ────────────────────────────────────────────────

    def test_logout_with_valid_cookie_returns_200(self):
        refresh = self._get_refresh_token()
        client = self._client_with_cookie(str(refresh))
        res = client.post('/api/auth/logout/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

    # ── 2. Cookie cleared in response ────────────────────────────────────────

    def test_logout_clears_refresh_cookie(self):
        """
        After logout the Set-Cookie header must expire / clear the cookie.
        DRF's delete_cookie() sets max_age=0 and expires to a past date,
        which tells the browser to delete it.
        """
        refresh = self._get_refresh_token()
        client = self._client_with_cookie(str(refresh))
        res = client.post('/api/auth/logout/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        # The cookie must appear in the response with an expiry that removes it.
        # Django's delete_cookie sets the cookie value to '' and max_age=0.
        cookie = res.cookies.get('refresh_token')
        self.assertIsNotNone(cookie, 'refresh_token cookie missing from response')
        # max_age=0 or a past expires date signals deletion to the browser.
        self.assertEqual(cookie['max-age'], 0)

    # ── 3. Refresh after logout returns 401 ──────────────────────────────────

    def test_refresh_after_logout_fails(self):
        """
        Using the blacklisted refresh token at /api/token/refresh/ must fail
        with HTTP 401 (the blacklist entry prevents re-use).
        """
        refresh = self._get_refresh_token()
        token_str = str(refresh)

        # Logout first
        logout_client = self._client_with_cookie(token_str)
        logout_res = logout_client.post('/api/auth/logout/')
        self.assertEqual(logout_res.status_code, status.HTTP_200_OK)

        # Attempt to refresh with the now-blacklisted token
        refresh_client = self._client_with_cookie(token_str)
        res = refresh_client.post('/api/token/refresh/')
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)

    # ── 4. No cookie → 200 (safe no-op) ─────────────────────────────────────

    def test_logout_without_cookie_returns_200(self):
        res = self.client.post('/api/auth/logout/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

    # ── 5. Unauthenticated (no access token, no cookie) → 200 ───────────────

    def test_logout_unauthenticated_returns_200(self):
        """AllowAny + no authentication_classes — endpoint must work without any token."""
        anonymous_client = APIClient()
        res = anonymous_client.post('/api/auth/logout/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

    # ── 6. Garbage token value → 200 (safe no-op) ────────────────────────────

    def test_logout_with_invalid_token_returns_200(self):
        client = self._client_with_cookie('notavalidtoken')
        res = client.post('/api/auth/logout/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

    # ── 7. Response body does not leak token values ───────────────────────────

    def test_logout_response_does_not_include_token(self):
        refresh = self._get_refresh_token()
        token_str = str(refresh)
        client = self._client_with_cookie(token_str)
        res = client.post('/api/auth/logout/')
        response_text = str(res.data)
        # The raw token string (which is long and JWT-shaped) must not appear.
        self.assertNotIn(token_str, response_text)
        # Sanity-check: confirm the fixed message is present instead.
        self.assertIn('Logged out successfully', response_text)

    # ── 8. Blacklisted token → 200 (idempotent) ──────────────────────────────

    def test_logout_blacklists_refresh_token(self):
        """
        After logout, the token's jti must appear in the blacklist table.
        """
        from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
        refresh = self._get_refresh_token()
        token_str = str(refresh)

        client = self._client_with_cookie(token_str)
        res = client.post('/api/auth/logout/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        jti = refresh['jti']
        outstanding = OutstandingToken.objects.filter(jti=jti).first()
        self.assertIsNotNone(outstanding, 'No OutstandingToken found for this jti')
        self.assertTrue(
            BlacklistedToken.objects.filter(token=outstanding).exists(),
            'Token was not added to the blacklist after logout',
        )

    # ── 9. M4 fix: audit log created on valid logout ─────────────────────────

    def test_logout_creates_audit_log_entry(self):
        """
        M4 fix: LogoutView has authentication_classes=[] so request.user is
        always AnonymousUser. The audit log must still be written by extracting
        the user_id from the refresh token payload before blacklisting.
        """
        from core.models import AuditLog
        refresh = self._get_refresh_token()
        client = self._client_with_cookie(str(refresh))

        initial_count = AuditLog.objects.filter(
            action='user.logout', user=self.user
        ).count()

        res = client.post('/api/auth/logout/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        self.assertEqual(
            AuditLog.objects.filter(action='user.logout', user=self.user).count(),
            initial_count + 1,
            'Expected one audit log entry for user.logout after valid logout',
        )

    # ── 10. M4 fix: no audit log without cookie ───────────────────────────────

    def test_logout_without_cookie_creates_no_audit_log(self):
        """
        No refresh cookie → no user identity to log → no audit entry.
        """
        from core.models import AuditLog
        initial_count = AuditLog.objects.filter(action='user.logout').count()

        res = APIClient().post('/api/auth/logout/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        self.assertEqual(
            AuditLog.objects.filter(action='user.logout').count(),
            initial_count,
            'Expected no audit log entry when no refresh cookie is present',
        )

    # ── 11. M2 fix: delete_cookie uses explicit path='/' ─────────────────────

    def test_logout_cookie_cleared_with_root_path(self):
        """
        M2 fix: response.delete_cookie must pass path='/' so the browser
        matches the cookie regardless of the current URL path.
        Django's test client exposes cookie attributes via res.cookies.
        """
        refresh = self._get_refresh_token()
        client = self._client_with_cookie(str(refresh))
        res = client.post('/api/auth/logout/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        cookie = res.cookies.get('refresh_token')
        self.assertIsNotNone(cookie, 'refresh_token cookie missing from response')
        self.assertEqual(cookie['path'], '/', 'delete_cookie must use path="/"')


# ── H2 fix: InternalResetPasswordView must not return token in production ─────

class InternalResetPasswordViewTests(TestCase):
    """
    H2 fix: The internal reset-password endpoint must not return the signed
    reset token in the response body when DEBUG=False (production mode).
    In DEBUG=True (dev mode) it may return the token for demo convenience.
    """

    def setUp(self):
        self.company = make_company()
        self.staff_user = CustomUser.objects.create_user(
            username='staff@internal.local',
            email='staff@internal.local',
            password='pass123',
            role='admin',
            is_staff=True,
        )
        self.staff_user.company = self.company
        self.staff_user.save()
        self.target_user = make_admin(self.company, email='target@test.local')
        self.client = auth_client(self.staff_user)

    def test_reset_token_not_in_response_in_production_mode(self):
        """
        H2 fix: With DEBUG=False the endpoint must NOT include 'reset_token'
        in the response body.
        """
        from unittest.mock import patch
        with patch.object(__import__('django.conf', fromlist=['settings']).settings, 'DEBUG', False):
            res = self.client.post(f'/api/internal/users/{self.target_user.id}/reset-password/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertNotIn('reset_token', res.data)

    def test_reset_token_returned_in_debug_mode(self):
        """
        Dev convenience: In DEBUG=True the endpoint returns the token so
        developers can test password-reset flow without SMTP.
        """
        from unittest.mock import patch
        with patch.object(__import__('django.conf', fromlist=['settings']).settings, 'DEBUG', True):
            res = self.client.post(f'/api/internal/users/{self.target_user.id}/reset-password/')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertIn('reset_token', res.data)

    def test_reset_unknown_user_returns_404_in_debug_mode(self):
        """
        404 for unknown user still works in DEBUG mode (no change to that path).
        """
        from unittest.mock import patch
        with patch.object(__import__('django.conf', fromlist=['settings']).settings, 'DEBUG', True):
            res = self.client.post('/api/internal/users/999999/reset-password/')
        self.assertEqual(res.status_code, status.HTTP_404_NOT_FOUND)
