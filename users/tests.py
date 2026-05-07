import os
from decimal import Decimal
from unittest.mock import patch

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


# ── T02: Cache backend config ─────────────────────────────────────────────────

class CacheBackendConfigTests(TestCase):
    """Verify test suite uses LocMemCache, not Redis — tests must pass offline."""

    def test_default_cache_backend_is_locmem_in_test_settings(self):
        from django.core.cache import caches
        from django.core.cache.backends.locmem import LocMemCache
        # caches['default'] returns the real backend instance (not a proxy).
        self.assertIsInstance(
            caches['default'],
            LocMemCache,
            "Test suite must use LocMemCache (not Redis) to pass offline. "
            "Check DJANGO_SETTINGS_MODULE — should be settings.dev.",
        )


# ── T04: SMTP email configuration ─────────────────────────────────────────────

class TeamInviteEmailTests(TestCase):
    """
    Verify that TeamInviteView sends email via send_mail and handles SMTP
    failures gracefully without rolling back the invited user record.
    All tests mock send_mail — no real SMTP calls are made.
    """

    def setUp(self):
        self.company = make_company()
        self.admin = make_admin(self.company)
        self.client = auth_client(self.admin)

    def test_invite_sends_email(self):
        """
        POST /api/team/invite/ with valid data calls send_mail with the
        correct subject, recipient matching the invited email address, and
        from_email matching settings.DEFAULT_FROM_EMAIL.
        """
        with patch('users.views.send_mail') as mock_send:
            mock_send.return_value = 1  # send_mail returns the number of sent messages
            res = self.client.post('/api/team/invite/', {
                'name': 'Jane Doe',
                'email': 'jane@example.com',
                'role': 'staff',
            }, format='json')

        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        mock_send.assert_called_once()
        call_kwargs = mock_send.call_args
        # Positional or keyword args — unify access via call_args
        args, kwargs = call_kwargs
        subject = args[0] if args else kwargs.get('subject')
        recipient_list = args[3] if len(args) > 3 else kwargs.get('recipient_list')
        from_email = args[2] if len(args) > 2 else kwargs.get('from_email')

        self.assertIn('Invitación', subject)
        self.assertIn('jane@example.com', recipient_list)
        self.assertEqual(from_email, settings.DEFAULT_FROM_EMAIL)

    def test_invite_email_failure_returns_503(self):
        """
        When send_mail raises an exception (simulating SMTP failure), the
        endpoint must return HTTP 503 and the invited user must still exist
        in the database with is_active=False (user creation is not rolled back).
        """
        with patch('users.views.send_mail', side_effect=Exception('SMTP error')):
            res = self.client.post('/api/team/invite/', {
                'name': 'Bob Smith',
                'email': 'bob@example.com',
                'role': 'staff',
            }, format='json')

        self.assertEqual(res.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        # User must be created even though email failed
        self.assertTrue(
            CustomUser.objects.filter(email='bob@example.com').exists(),
            'Invited user should be created in DB even when email fails',
        )
        invited_user = CustomUser.objects.get(email='bob@example.com')
        self.assertFalse(
            invited_user.is_active,
            'Invited user must be inactive until they accept the invite',
        )


class ProdSettingsEmailGuardTests(TestCase):
    """
    Verify that the production settings email guard raises ImproperlyConfigured
    when EMAIL_HOST or EMAIL_HOST_PASSWORD are missing.

    Strategy: settings.prod is not loaded by the dev test runner. We import it
    inside a patched environment (with REDIS_URL, EMAIL_HOST, EMAIL_HOST_PASSWORD
    set to valid sentinel values) so the module-level guards pass at import time.
    sys.modules is reset between tests so each import is fresh.  Once the module
    is loaded we call _check_email_config directly with the values under test.
    """

    # Environment that satisfies ALL module-level guards in prod.py so the
    # module can be imported without raising during setUp.
    # T06: extended with INVITE_TOKEN_SECRET and PASSWORD_RESET_TOKEN_SECRET so
    # the new token-hardening guards introduced in Task 06 do not block import.
    _VALID_PROD_ENV = {
        'SECRET_KEY': 'test-secret-key-for-prod-settings-test',
        'REDIS_URL': 'redis://redis:6379/1',
        'EMAIL_HOST': 'smtp.resend.com',
        'EMAIL_HOST_USER': 'resend',
        'EMAIL_HOST_PASSWORD': 're_live_test_key',
        'INVITE_TOKEN_SECRET': 'a-valid-independent-invite-secret-string-longer-than-50-chars-xyz',
        'PASSWORD_RESET_TOKEN_SECRET': 'a-valid-independent-reset-secret-string-longer-than-50-chars-xyz',
    }

    def _import_prod_check_email_config(self):
        """
        Import settings.prod with a fully valid environment so the module loads
        without raising, then return the _check_email_config function.

        Both settings.prod and settings.base are flushed from sys.modules so
        that os.environ changes made by patch.dict are actually picked up when
        base.py reads INVITE_TOKEN_SECRET, PASSWORD_RESET_TOKEN_SECRET, etc.
        """
        import importlib
        import sys

        # Remove cached modules so the import is fresh under the patched env.
        for mod_name in list(sys.modules.keys()):
            if 'settings.prod' in mod_name or mod_name == 'settings.prod' \
                    or 'settings.base' in mod_name or mod_name == 'settings.base':
                del sys.modules[mod_name]

        with patch.dict(os.environ, self._VALID_PROD_ENV, clear=False):
            prod = importlib.import_module('settings.prod')

        return prod._check_email_config

    def test_missing_email_host_raises_improperly_configured(self):
        """
        _check_email_config('', 'some-api-key') must raise ImproperlyConfigured
        with a message mentioning EMAIL_HOST.
        """
        from django.core.exceptions import ImproperlyConfigured

        check_fn = self._import_prod_check_email_config()

        with self.assertRaises(ImproperlyConfigured) as ctx:
            check_fn('', 're_some_api_key')

        self.assertIn('EMAIL_HOST', str(ctx.exception))

    def test_missing_email_password_raises_improperly_configured(self):
        """
        _check_email_config('smtp.resend.com', '') must raise ImproperlyConfigured
        with a message mentioning EMAIL_HOST_PASSWORD.
        """
        from django.core.exceptions import ImproperlyConfigured

        check_fn = self._import_prod_check_email_config()

        with self.assertRaises(ImproperlyConfigured) as ctx:
            check_fn('smtp.resend.com', '')

        self.assertIn('EMAIL_HOST_PASSWORD', str(ctx.exception))

    def test_valid_email_config_does_not_raise(self):
        """
        _check_email_config with both host and password present must not raise.
        """
        check_fn = self._import_prod_check_email_config()

        # Should complete without raising
        try:
            check_fn('smtp.resend.com', 're_live_abc123')
        except Exception as exc:
            self.fail(f'_check_email_config raised unexpectedly: {exc}')


# ── T06: Password reset request ───────────────────────────────────────────────

class PasswordResetRequestTests(TestCase):
    """
    Tests for POST /api/auth/password-reset/request/

    The endpoint is enumeration-safe: it always returns 200 regardless of
    whether the email matches an active user, an inactive user, or nobody.
    """

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.company = make_company()
        self.user = CustomUser.objects.create_user(
            username='reset@test.local',
            email='reset@test.local',
            password='pass123',
            role='staff',
            is_active=True,
        )
        self.user.company = self.company
        self.user.save()
        self.client = APIClient()

    def tearDown(self):
        from django.core.cache import cache
        cache.clear()

    def test_valid_email_returns_200(self):
        with patch('users.views.send_mail'):
            res = self.client.post('/api/auth/password-reset/request/', {
                'email': 'reset@test.local',
            }, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

    def test_unknown_email_returns_200(self):
        with patch('users.views.send_mail'):
            res = self.client.post('/api/auth/password-reset/request/', {
                'email': 'nobody@test.local',
            }, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

    def test_inactive_user_returns_200(self):
        inactive = CustomUser.objects.create_user(
            username='inactive@test.local',
            email='inactive@test.local',
            password='pass123',
            role='staff',
            is_active=False,
        )
        inactive.company = self.company
        inactive.save()
        with patch('users.views.send_mail'):
            res = self.client.post('/api/auth/password-reset/request/', {
                'email': 'inactive@test.local',
            }, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

    def test_sends_email_to_correct_address(self):
        with patch('users.views.send_mail') as mock_send:
            mock_send.return_value = 1
            self.client.post('/api/auth/password-reset/request/', {
                'email': 'reset@test.local',
            }, format='json')
        mock_send.assert_called_once()
        args, kwargs = mock_send.call_args
        recipient_list = args[3] if len(args) > 3 else kwargs.get('recipient_list')
        self.assertIn('reset@test.local', recipient_list)

    def test_email_body_contains_reset_link(self):
        with patch('users.views.send_mail') as mock_send:
            mock_send.return_value = 1
            self.client.post('/api/auth/password-reset/request/', {
                'email': 'reset@test.local',
            }, format='json')
        args, kwargs = mock_send.call_args
        body = args[1] if len(args) > 1 else kwargs.get('message')
        self.assertIn('/reset-password?token=', body)

    def test_smtp_failure_still_returns_200(self):
        with patch('users.views.send_mail', side_effect=Exception('SMTP down')):
            res = self.client.post('/api/auth/password-reset/request/', {
                'email': 'reset@test.local',
            }, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)

    def test_missing_email_returns_400(self):
        res = self.client.post('/api/auth/password-reset/request/', {}, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)


# ── T06: Password reset confirm ───────────────────────────────────────────────

class PasswordResetConfirmTests(TestCase):
    """
    Tests for POST /api/auth/password-reset/confirm/
    """

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.company = make_company()
        self.user = CustomUser.objects.create_user(
            username='confirm@test.local',
            email='confirm@test.local',
            password='OldPassword123!',
            role='staff',
            is_active=True,
        )
        self.user.company = self.company
        self.user.save()
        self.client = APIClient()
        self.valid_token = signing.dumps(
            {'user_id': self.user.id, 'email': self.user.email, 'password_hash': self.user.password},
            key=settings.PASSWORD_RESET_TOKEN_SECRET,
            salt='password-reset',
        )

    def test_valid_token_sets_password(self):
        res = self.client.post('/api/auth/password-reset/confirm/', {
            'token': self.valid_token,
            'password': 'NewStrongPass99!',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('NewStrongPass99!'))

    def test_expired_token_returns_400(self):
        from unittest.mock import patch as mock_patch
        with mock_patch(
            'users.views.signing.loads',
            side_effect=signing.SignatureExpired('expired'),
        ):
            res = self.client.post('/api/auth/password-reset/confirm/', {
                'token': self.valid_token,
                'password': 'NewStrongPass99!',
            }, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('expirado', res.data.get('error', '').lower())

    def test_invalid_token_returns_400(self):
        res = self.client.post('/api/auth/password-reset/confirm/', {
            'token': 'completelygarbagetoken',
            'password': 'NewStrongPass99!',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_tampered_token_returns_400(self):
        res = self.client.post('/api/auth/password-reset/confirm/', {
            'token': self.valid_token + 'x',
            'password': 'NewStrongPass99!',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_missing_fields_returns_400(self):
        res = self.client.post('/api/auth/password-reset/confirm/', {}, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_weak_password_returns_400(self):
        res = self.client.post('/api/auth/password-reset/confirm/', {
            'token': self.valid_token,
            'password': 'abc',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def tearDown(self):
        from django.core.cache import cache
        cache.clear()

    def test_creates_audit_log(self):
        from core.models import AuditLog
        initial_count = AuditLog.objects.filter(
            action='user.password_reset', user=self.user
        ).count()
        res = self.client.post('/api/auth/password-reset/confirm/', {
            'token': self.valid_token,
            'password': 'NewStrongPass99!',
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(
            AuditLog.objects.filter(action='user.password_reset', user=self.user).count(),
            initial_count + 1,
        )


# ── T06: Invite token secret hardening ───────────────────────────────────────

class InviteTokenSecretHardeningTests(TestCase):
    """
    Verify that prod.py guard functions raise ImproperlyConfigured when
    INVITE_TOKEN_SECRET or PASSWORD_RESET_TOKEN_SECRET are missing or set to
    their insecure default derivations.

    Strategy: import settings.prod with ALL guards satisfied (using _VALID_PROD_ENV
    that now includes both token secrets), then call the guard functions directly
    with the values under test.
    """

    _VALID_PROD_ENV = {
        'SECRET_KEY': 'test-secret-key-for-prod-settings-test',
        'REDIS_URL': 'redis://redis:6379/1',
        'EMAIL_HOST': 'smtp.resend.com',
        'EMAIL_HOST_USER': 'resend',
        'EMAIL_HOST_PASSWORD': 're_live_test_key',
        'INVITE_TOKEN_SECRET': 'a-valid-independent-invite-secret-string-longer-than-50-chars-xyz',
        'PASSWORD_RESET_TOKEN_SECRET': 'a-valid-independent-reset-secret-string-longer-than-50-chars-xyz',
    }

    def _import_prod_guard_functions(self):
        """
        Import settings.prod with a fully valid environment so the module loads
        without raising, then return the two token-secret guard functions.

        Both settings.prod and settings.base are flushed from sys.modules so
        that os.environ changes made by patch.dict are actually picked up when
        base.py reads INVITE_TOKEN_SECRET and PASSWORD_RESET_TOKEN_SECRET.
        """
        import importlib
        import sys

        for mod_name in list(sys.modules.keys()):
            if 'settings.prod' in mod_name or mod_name == 'settings.prod' \
                    or 'settings.base' in mod_name or mod_name == 'settings.base':
                del sys.modules[mod_name]

        with patch.dict(os.environ, self._VALID_PROD_ENV, clear=False):
            prod = importlib.import_module('settings.prod')

        return prod._check_invite_token_secret, prod._check_password_reset_token_secret

    def test_invite_secret_raises_if_missing(self):
        from django.core.exceptions import ImproperlyConfigured
        check_invite, _ = self._import_prod_guard_functions()
        with self.assertRaises(ImproperlyConfigured):
            check_invite('', 'somekey')

    def test_invite_secret_raises_if_equals_default(self):
        from django.core.exceptions import ImproperlyConfigured
        check_invite, _ = self._import_prod_guard_functions()
        with self.assertRaises(ImproperlyConfigured):
            check_invite('somekey-invite', 'somekey')

    def test_password_reset_secret_raises_if_missing(self):
        from django.core.exceptions import ImproperlyConfigured
        _, check_reset = self._import_prod_guard_functions()
        with self.assertRaises(ImproperlyConfigured):
            check_reset('', 'somekey', 'different-invite-secret-of-adequate-length-123456789')

    def test_password_reset_secret_raises_if_equals_default(self):
        from django.core.exceptions import ImproperlyConfigured
        _, check_reset = self._import_prod_guard_functions()
        with self.assertRaises(ImproperlyConfigured):
            check_reset('somekey-password-reset', 'somekey', 'different-invite-secret-of-adequate-length-123456789')

    def test_both_valid_does_not_raise(self):
        check_invite, check_reset = self._import_prod_guard_functions()
        invite_secret = 'an-independent-random-invite-secret-of-adequate-length-xyz'
        reset_secret = 'an-independent-random-reset-secret-of-adequate-length-abc'
        try:
            check_invite(invite_secret, 'somekey')
            check_reset(reset_secret, 'somekey', invite_secret)
        except Exception as exc:
            self.fail(f'Guard functions raised unexpectedly: {exc}')

    # ── L-01: Length enforcement ──────────────────────────────────────────────

    def test_invite_secret_raises_if_too_short(self):
        from django.core.exceptions import ImproperlyConfigured
        check_invite, _ = self._import_prod_guard_functions()
        with self.assertRaises(ImproperlyConfigured):
            check_invite('x' * 49, 'somekey')

    def test_password_reset_secret_raises_if_too_short(self):
        from django.core.exceptions import ImproperlyConfigured
        _, check_reset = self._import_prod_guard_functions()
        different_invite = 'different_' + 'x' * 50
        with self.assertRaises(ImproperlyConfigured):
            check_reset('x' * 49, 'somekey', different_invite)

    def test_password_reset_secret_raises_if_same_as_invite(self):
        from django.core.exceptions import ImproperlyConfigured
        _, check_reset = self._import_prod_guard_functions()
        shared_secret = 'a' * 50
        with self.assertRaises(ImproperlyConfigured):
            check_reset(shared_secret, 'somekey', shared_secret)


# ── T06: AcceptInviteView already-active guard ────────────────────────────────

class AcceptInviteL02FixTests(TestCase):
    """
    Verify that AcceptInviteView returns 400 when the invited user is already
    active (i.e., they have already accepted the invite — replay-prevention fix).
    """

    def test_already_active_user_returns_400(self):
        company = make_company(ruc=NATURAL_PERSON_RUC2, name='InviteCo')
        # Create an already-active user (simulates post-acceptance state)
        user = CustomUser.objects.create_user(
            username='already@test.local',
            email='already@test.local',
            password='SomePassword1!',
            role='staff',
            is_active=True,
        )
        user.company = company
        user.save()

        # Build a valid invite token for this active user
        token = signing.dumps(
            {'user_id': user.id, 'email': user.email},
            key=settings.INVITE_TOKEN_SECRET,
            salt='invite',
        )

        res = APIClient().post('/api/auth/accept-invite/', {
            'token': token,
            'password': 'NewPassword99!',
        }, format='json')

        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('Invitación ya aceptada', res.data.get('error', ''))


# ── T06 Security Review: H-01 InternalResetPasswordView token fix ─────────────

class InternalResetPasswordH01Tests(TestCase):
    """
    H-01 fix: InternalResetPasswordView (DEBUG=True) must sign with
    PASSWORD_RESET_TOKEN_SECRET (not SECRET_KEY), include email and
    password_hash in payload, and use salt='password-reset' so tokens
    are accepted by PasswordResetConfirmView and are single-use.
    """

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.company = make_company()
        self.staff_user = CustomUser.objects.create_user(
            username='staff@h01.local',
            email='staff@h01.local',
            password='pass123',
            role='admin',
            is_staff=True,
        )
        self.staff_user.company = self.company
        self.staff_user.save()
        self.target_user = CustomUser.objects.create_user(
            username='target@h01.local',
            email='target@h01.local',
            password='OldPassword123!',
            role='staff',
            is_active=True,
        )
        self.target_user.company = self.company
        self.target_user.save()
        self.client = auth_client(self.staff_user)

    def tearDown(self):
        from django.core.cache import cache
        cache.clear()

    def test_debug_token_uses_password_reset_secret(self):
        """
        H-01: In DEBUG mode, the token returned by InternalResetPasswordView
        must be accepted by PasswordResetConfirmView (proving it is signed with
        PASSWORD_RESET_TOKEN_SECRET and salt='password-reset').
        """
        from unittest.mock import patch
        with patch.object(
            __import__('django.conf', fromlist=['settings']).settings, 'DEBUG', True
        ):
            res = self.client.post(
                f'/api/internal/users/{self.target_user.id}/reset-password/'
            )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        reset_token = res.data.get('reset_token')
        self.assertIsNotNone(reset_token, 'reset_token missing from DEBUG response')

        # The token must be usable by PasswordResetConfirmView
        confirm_res = APIClient().post('/api/auth/password-reset/confirm/', {
            'token': reset_token,
            'password': 'NewSecurePass99!',
        }, format='json')
        self.assertEqual(confirm_res.status_code, status.HTTP_200_OK)
        self.target_user.refresh_from_db()
        self.assertTrue(self.target_user.check_password('NewSecurePass99!'))

    def test_debug_token_is_single_use(self):
        """
        H-01 + M-03: A token generated in DEBUG mode must be rejected on the
        second use because the password hash changed after the first confirm.
        """
        from unittest.mock import patch
        with patch.object(
            __import__('django.conf', fromlist=['settings']).settings, 'DEBUG', True
        ):
            res = self.client.post(
                f'/api/internal/users/{self.target_user.id}/reset-password/'
            )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        reset_token = res.data.get('reset_token')

        # First use — must succeed
        confirm_client = APIClient()
        first_res = confirm_client.post('/api/auth/password-reset/confirm/', {
            'token': reset_token,
            'password': 'NewSecurePass99!',
        }, format='json')
        self.assertEqual(first_res.status_code, status.HTTP_200_OK)

        # Second use — must be rejected (password hash changed)
        second_res = confirm_client.post('/api/auth/password-reset/confirm/', {
            'token': reset_token,
            'password': 'AnotherPass88!',
        }, format='json')
        self.assertEqual(second_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('ya fue utilizado', second_res.data.get('error', ''))


# ── T06 Security Review: M-01 AcceptInviteView weak password ─────────────────

class AcceptInviteWeakPasswordTests(TestCase):
    """
    M-01 fix: AcceptInviteView must call validate_password before set_password
    and return 400 for passwords that fail Django's AUTH_PASSWORD_VALIDATORS.
    """

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.company = make_company(ruc=NATURAL_PERSON_RUC2, name='WeakPassCo')
        self.user = CustomUser.objects.create(
            username='weakpass@test.local',
            email='weakpass@test.local',
            role='staff',
            is_active=False,
        )
        self.user.company = self.company
        self.user.set_unusable_password()
        self.user.save()

    def tearDown(self):
        from django.core.cache import cache
        cache.clear()

    def test_invite_weak_password_returns_400(self):
        """
        M-01: A password that passes serializer min_length (8 chars) but fails
        Django's validate_password (all-numeric) must return 400 with 'error' key.
        """
        token = signing.dumps(
            {'user_id': self.user.id, 'email': self.user.email},
            key=settings.INVITE_TOKEN_SECRET,
            salt='invite',
        )
        res = APIClient().post('/api/auth/accept-invite/', {
            'token': token,
            'password': '12345678',  # passes min_length=8 but fails NumericPasswordValidator
        }, format='json')
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('error', res.data)


# ── T06 Security Review: M-02 PasswordResetConfirmView throttle ──────────────

class PasswordResetConfirmThrottleTests(TestCase):
    """
    M-02 fix: PasswordResetConfirmView must declare AuthRateThrottle.
    """

    def test_confirm_view_has_auth_rate_throttle(self):
        from users.views import PasswordResetConfirmView
        from core.throttles import AuthRateThrottle
        self.assertIn(
            AuthRateThrottle,
            PasswordResetConfirmView.throttle_classes,
            'PasswordResetConfirmView must have AuthRateThrottle in throttle_classes',
        )


# ── T06 Security Review: M-02 PasswordResetConfirmView throttle integration ───

class PasswordResetConfirmThrottleIntegrationTests(TestCase):
    """
    Integration test: verifies PasswordResetConfirmView returns HTTP 429 after
    the AuthRateThrottle limit is exceeded.

    Uses override_settings to set a low throttle rate so the test only needs
    3+1 requests. cache.clear() in setUp/tearDown prevents state from bleeding
    between tests.
    """

    def setUp(self):
        from django.core.cache import cache
        cache.clear()

    def tearDown(self):
        from django.core.cache import cache
        cache.clear()

    def test_password_reset_confirm_returns_429_after_limit(self):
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

            # Three requests — each should not be throttled (all return non-429)
            for i in range(3):
                res = client.post('/api/auth/password-reset/confirm/', {
                    'token': 'invalid-token',
                    'password': 'SomePassword1!',
                }, format='json')
                self.assertNotEqual(
                    res.status_code,
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    f'Request {i + 1} was unexpectedly throttled before the limit',
                )

            # Fourth request — must be throttled
            res = client.post('/api/auth/password-reset/confirm/', {
                'token': 'invalid-token',
                'password': 'SomePassword1!',
            }, format='json')
            self.assertEqual(
                res.status_code,
                status.HTTP_429_TOO_MANY_REQUESTS,
                'PasswordResetConfirmView must return 429 after auth throttle limit is exceeded',
            )


# ── T06 Security Review: M-03 single-use reset token ─────────────────────────

class PasswordResetTokenSingleUseTests(TestCase):
    """
    M-03 fix: A password-reset token must be rejected on the second use because
    the password_hash in the token no longer matches the stored hash.
    """

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.company = make_company()
        self.user = CustomUser.objects.create_user(
            username='singleuse@test.local',
            email='singleuse@test.local',
            password='OldPassword123!',
            role='staff',
            is_active=True,
        )
        self.user.company = self.company
        self.user.save()
        self.client = APIClient()
        # Token includes password_hash so single-use check can work
        self.token = signing.dumps(
            {
                'user_id': self.user.id,
                'email': self.user.email,
                'password_hash': self.user.password,
            },
            key=settings.PASSWORD_RESET_TOKEN_SECRET,
            salt='password-reset',
        )

    def tearDown(self):
        from django.core.cache import cache
        cache.clear()

    def test_token_cannot_be_reused_after_successful_reset(self):
        """
        M-03: Confirming a reset once changes the stored hash. The same token
        must be rejected with 400 on the second attempt.
        """
        # First confirm — must succeed
        first_res = self.client.post('/api/auth/password-reset/confirm/', {
            'token': self.token,
            'password': 'NewStrongPass99!',
        }, format='json')
        self.assertEqual(first_res.status_code, status.HTTP_200_OK)

        # Second confirm with the same token — must fail
        second_res = self.client.post('/api/auth/password-reset/confirm/', {
            'token': self.token,
            'password': 'AnotherPass88!',
        }, format='json')
        self.assertEqual(second_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('ya fue utilizado', second_res.data.get('error', ''))
