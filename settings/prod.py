import os
from .base import *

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
