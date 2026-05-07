import os
from django.core.exceptions import ImproperlyConfigured
from .base import *

# collectstatic target directory — Gunicorn CMD runs collectstatic before
# starting workers. Nginx (or WhiteNoise in future) serves files from here.
STATIC_ROOT = BASE_DIR / "staticfiles"

DEBUG = False

ALLOWED_HOSTS = os.environ.get('ALLOWED_HOSTS', '').split(',')

CORS_ALLOWED_ORIGINS = [
    o for o in os.environ.get('CORS_ALLOWED_ORIGINS', '').split(',') if o.strip()
]

# H1 fix: COOKIE_SECURE must be True unconditionally in production.
# Do NOT set via env var — a missing env var would leave the refresh cookie
# without the Secure flag, which browsers silently reject for SameSite=None.
COOKIE_SECURE = True

# M1 fix: Required so browsers send the httpOnly refresh cookie on
# cross-origin requests. Without this the whole cookie-based auth flow is
# silently broken in production (browsers block credentialed cross-origin
# requests when the server does not explicitly allow them).
CORS_ALLOW_CREDENTIALS = True

SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# Redis-backed cache — required in production for shared throttle state
# across Gunicorn workers. REDIS_URL must be set explicitly; a missing value
# means throttle counters are NOT shared between workers (silent correctness bug).
_redis_url = os.environ.get('REDIS_URL')
if not _redis_url:
    raise ImproperlyConfigured(
        "REDIS_URL is required in production. "
        "Set it to your Redis connection string (e.g. redis://redis:6379/1)."
    )

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": _redis_url,
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
            "SOCKET_CONNECT_TIMEOUT": 5,
            "SOCKET_TIMEOUT": 5,
            "CONNECTION_POOL_KWARGS": {"max_connections": 50},
            "IGNORE_EXCEPTIONS": False,
        },
        "KEY_PREFIX": "forgeflow",
    }
}

# ── Email (Resend via SMTP) ───────────────────────────────────────────────────
# Hardcoded to SMTP backend in production — do not change to console backend
# via env var, as that would silently drop all outbound mail in prod.
EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = os.environ.get('EMAIL_HOST', '')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True').lower() == 'true'
EMAIL_USE_SSL = os.environ.get('EMAIL_USE_SSL', 'False').lower() == 'true'


def _check_email_config(host, password):
    """Validate required SMTP env vars at startup. Raises ImproperlyConfigured if missing."""
    if not host:
        raise ImproperlyConfigured(
            "EMAIL_HOST is required in production. "
            "Set it to your SMTP host (e.g. smtp.resend.com)."
        )
    if not password:
        raise ImproperlyConfigured(
            "EMAIL_HOST_PASSWORD is required in production. "
            "Set it to your Resend API key (treat as secret, never commit)."
        )


_check_email_config(EMAIL_HOST, EMAIL_HOST_PASSWORD)


def _check_invite_token_secret(secret, secret_key):
    if not secret or secret == secret_key + "-invite":
        raise ImproperlyConfigured(
            "INVITE_TOKEN_SECRET must be set to an independent random secret in production. "
            "Do not use the default derivation from SECRET_KEY."
        )
    if len(secret) < 50:
        raise ImproperlyConfigured(
            "INVITE_TOKEN_SECRET must be at least 50 characters long."
        )


def _check_password_reset_token_secret(secret, secret_key, invite_secret):
    if not secret or secret == secret_key + "-password-reset":
        raise ImproperlyConfigured(
            "PASSWORD_RESET_TOKEN_SECRET must be set to an independent random secret in production."
        )
    if len(secret) < 50:
        raise ImproperlyConfigured(
            "PASSWORD_RESET_TOKEN_SECRET must be at least 50 characters long."
        )
    if secret == invite_secret:
        raise ImproperlyConfigured(
            "PASSWORD_RESET_TOKEN_SECRET must differ from INVITE_TOKEN_SECRET."
        )


_check_invite_token_secret(INVITE_TOKEN_SECRET, SECRET_KEY)
_check_password_reset_token_secret(PASSWORD_RESET_TOKEN_SECRET, SECRET_KEY, INVITE_TOKEN_SECRET)
