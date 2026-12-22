"""
Staging / demo settings.

Railway demo environment: secure cookies and HTTPS like production, but
USE_FAKE_* defaults ON so no live Razorpay/Meta/SES traffic is required.
Demo-only URLs (outbox, simulate payment) are gated by DEMO_FEATURES_ENABLED.

Never loads .env (see env_utils.should_read_dotenv).
"""

import os

from .base import *  # noqa: F401, F403
from .base import env
from .env_utils import validate_staging_settings

# ---------------------------------------------------------------------------
# Debug — False on Railway demo (secure cookies / no OTP console leaks)
# ---------------------------------------------------------------------------
DEBUG = False

# ---------------------------------------------------------------------------
# Security — same posture as production for the Railway HTTPS proxy.
# Local Docker staging verification may set SECURE_SSL_REDIRECT=0 and
# SESSION/CSRF_COOKIE_SECURE=0 for plain HTTP (never do this on Railway).
# ---------------------------------------------------------------------------
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=3_600)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SESSION_COOKIE_SECURE = env.bool("SESSION_COOKIE_SECURE", default=True)
CSRF_COOKIE_SECURE = env.bool("CSRF_COOKIE_SECURE", default=True)
SECURE_BROWSER_XSS_FILTER = True

SESSION_COOKIE_DOMAIN = env("SESSION_COOKIE_DOMAIN", default=None)
CSRF_COOKIE_DOMAIN = env("CSRF_COOKIE_DOMAIN", default=None)

# ---------------------------------------------------------------------------
# Demo features — staging only
# ---------------------------------------------------------------------------
DEMO_FEATURES_ENABLED = True

# Fake providers default ON. Razorpay TEST keys flip payment fake off.
_rzp_key = env("RAZORPAY_KEY_ID", default="")
_rzp_secret = env("RAZORPAY_KEY_SECRET", default="")
_fake_pay_default = not (
    _rzp_key.startswith("rzp_test_") and bool((_rzp_secret or "").strip())
)
USE_FAKE_PAYMENT_GATEWAY = env(
    "USE_FAKE_PAYMENT_GATEWAY", default=_fake_pay_default
)
USE_FAKE_COMMUNICATIONS = env("USE_FAKE_COMMUNICATIONS", default=True)

# ---------------------------------------------------------------------------
# Media: S3/R2 when credentials present; else local disk (ephemeral on Railway)
# ---------------------------------------------------------------------------
if AWS_ACCESS_KEY_ID:  # noqa: F405
    STORAGES["default"] = {  # noqa: F405
        "BACKEND": "storages.backends.s3boto3.S3Boto3Storage",
    }
    AWS_DEFAULT_ACL = None
    AWS_S3_OBJECT_PARAMETERS = {"CacheControl": "max-age=86400"}
    AWS_QUERYSTRING_AUTH = False
else:
    STORAGES["default"] = {  # noqa: F405
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    }

# ---------------------------------------------------------------------------
# Email — console-safe default when fakes on; Anymail when configured
# ---------------------------------------------------------------------------
if USE_FAKE_COMMUNICATIONS:
    EMAIL_BACKEND = env(
        "EMAIL_BACKEND",
        default="django.core.mail.backends.console.EmailBackend",
    )
else:
    EMAIL_BACKEND = env(
        "EMAIL_BACKEND",
        default="anymail.backends.amazon_ses.EmailBackend",
    )

# ---------------------------------------------------------------------------
# Sentry (optional on staging)
# ---------------------------------------------------------------------------
_sentry_dsn = env("SENTRY_DSN", default="")
if _sentry_dsn:
    import sentry_sdk

    sentry_sdk.init(
        dsn=_sentry_dsn,
        traces_sample_rate=env.float("SENTRY_TRACES_SAMPLE_RATE", default=0.05),
        profiles_sample_rate=env.float("SENTRY_PROFILES_SAMPLE_RATE", default=0.0),
        send_default_pii=False,
        environment="staging",
    )

LOGGING["root"]["level"] = "INFO"  # noqa: F405

# ---------------------------------------------------------------------------
# Throttles — relaxed for school-owner demos (still rate-limited)
# ---------------------------------------------------------------------------
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"].update(  # noqa: F405
    {
        "anon": "120/minute",
        "user": "300/minute",
        "enquiry": "30/hour",
        "contact": "30/hour",
        "demo_booking": "20/hour",
        "otp_request": "60/hour",
        "login": "60/hour",
        "password_reset": "30/hour",
    }
)
OTP_REQUEST_THROTTLE_RATE = "60/hour"
LOGIN_THROTTLE_RATE = "60/hour"

# ---------------------------------------------------------------------------
# Boot-time safety
# ---------------------------------------------------------------------------
validate_staging_settings(
    secret_key=SECRET_KEY,  # noqa: F405
    ip_hash_key=IP_HASH_KEY,  # noqa: F405
    database_url=os.environ.get("DATABASE_URL", ""),
    redis_url=os.environ.get("REDIS_URL", ""),
    frontend_url=FRONTEND_URL,  # noqa: F405
    use_fake_payment_gateway=USE_FAKE_PAYMENT_GATEWAY,
    use_fake_communications=USE_FAKE_COMMUNICATIONS,
    razorpay_key_id=RAZORPAY_KEY_ID,  # noqa: F405
    razorpay_key_secret=RAZORPAY_KEY_SECRET,  # noqa: F405
    razorpay_webhook_secret=RAZORPAY_WEBHOOK_SECRET,  # noqa: F405
    whatsapp_token=WHATSAPP_TOKEN,  # noqa: F405
    whatsapp_phone_number_id=WHATSAPP_PHONE_NUMBER_ID,  # noqa: F405
    whatsapp_app_secret=WHATSAPP_APP_SECRET,  # noqa: F405
    whatsapp_verify_token=WHATSAPP_VERIFY_TOKEN,  # noqa: F405
)
