"""
Local development settings.

Extends base.py with development-friendly defaults.
Fake payment/communications gateways default ON for local safety.
"""

from .base import *  # noqa: F401, F403
from .base import env

# ---------------------------------------------------------------------------
# Debug
# ---------------------------------------------------------------------------
DEBUG = env("DJANGO_DEBUG", default=True)

# ---------------------------------------------------------------------------
# Hosts
# ---------------------------------------------------------------------------
ALLOWED_HOSTS = env("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1", "0.0.0.0", "10.0.2.2"])

# ---------------------------------------------------------------------------
# Email (console backend for local dev unless overridden)
# ---------------------------------------------------------------------------
EMAIL_BACKEND = env(
    "EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend"
)

# ---------------------------------------------------------------------------
# Fake providers — default true locally so no live API calls
# ---------------------------------------------------------------------------
USE_FAKE_PAYMENT_GATEWAY = env("USE_FAKE_PAYMENT_GATEWAY", default=True)
USE_FAKE_COMMUNICATIONS = env("USE_FAKE_COMMUNICATIONS", default=True)

# Opt into staging demo routes (outbox / simulate-pay / OTP in outbox).
# Default on for local testing; set DEMO_FEATURES_ENABLED=0 to disable.
DEMO_FEATURES_ENABLED = env.bool("DEMO_FEATURES_ENABLED", default=True)

# Opt into staging demo routes (outbox / simulate-pay / OTP in outbox).
# Set DEMO_FEATURES_ENABLED=0 to exercise production-like URL surface locally.
DEMO_FEATURES_ENABLED = env.bool("DEMO_FEATURES_ENABLED", default=True)

# Dedicated local HMAC key when unset (never reuse SECRET_KEY; not for production).
if not (IP_HASH_KEY or "").strip():  # noqa: F405
    IP_HASH_KEY = "local-dev-ip-hash-key-not-for-prod"

# ---------------------------------------------------------------------------
# Static files — simpler storage for dev
# ---------------------------------------------------------------------------
STORAGES = {
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
}

# ---------------------------------------------------------------------------
# Throttle rates — relaxed for development / local demos
# ---------------------------------------------------------------------------
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"].update(  # noqa: F405
    {
        "anon": "600/minute",
        "user": "1200/minute",
        "enquiry": "60/hour",
        "contact": "60/hour",
        "demo_booking": "30/hour",
        "otp_request": "60/hour",
        "login": "60/hour",
    }
)
OTP_REQUEST_THROTTLE_RATE = "60/hour"
LOGIN_THROTTLE_RATE = "60/hour"
