"""
Production settings.

Extends base.py with security hardening, S3 storage, and Sentry.
Refuses to boot with fake provider flags or empty required secrets.
Never loads .env (see env_utils.should_read_dotenv).
"""

from .base import *  # noqa: F401, F403
from .base import env
from .env_utils import validate_production_settings

# ---------------------------------------------------------------------------
# Debug — MUST be False
# ---------------------------------------------------------------------------
DEBUG = False

# ---------------------------------------------------------------------------
# Security
# ---------------------------------------------------------------------------
SECURE_SSL_REDIRECT = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = 31_536_000  # 1 year
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_BROWSER_XSS_FILTER = True

# Cross-domain cookies (frontend and API on sibling subdomains)
SESSION_COOKIE_DOMAIN = env("SESSION_COOKIE_DOMAIN", default=None)
CSRF_COOKIE_DOMAIN = env("CSRF_COOKIE_DOMAIN", default=None)

# ---------------------------------------------------------------------------
# Fake flags / demo features — production forbids them (also validated below)
# ---------------------------------------------------------------------------
USE_FAKE_PAYMENT_GATEWAY = env("USE_FAKE_PAYMENT_GATEWAY", default=False)
USE_FAKE_COMMUNICATIONS = env("USE_FAKE_COMMUNICATIONS", default=False)
DEMO_FEATURES_ENABLED = False

# ---------------------------------------------------------------------------
# S3-compatible file storage (production)
# ---------------------------------------------------------------------------
if AWS_ACCESS_KEY_ID:  # noqa: F405
    STORAGES["default"] = {  # noqa: F405
        "BACKEND": "storages.backends.s3boto3.S3Boto3Storage",
    }
    AWS_DEFAULT_ACL = None
    AWS_S3_OBJECT_PARAMETERS = {"CacheControl": "max-age=86400"}
    AWS_QUERYSTRING_AUTH = False

# ---------------------------------------------------------------------------
# Email — prefer Anymail Amazon SES in production
# ---------------------------------------------------------------------------
EMAIL_BACKEND = env(
    "EMAIL_BACKEND",
    default="anymail.backends.amazon_ses.EmailBackend",
)

# ---------------------------------------------------------------------------
# Sentry
# ---------------------------------------------------------------------------
_sentry_dsn = env("SENTRY_DSN", default="")
if _sentry_dsn:
    import sentry_sdk

    sentry_sdk.init(
        dsn=_sentry_dsn,
        traces_sample_rate=env.float("SENTRY_TRACES_SAMPLE_RATE", default=0.1),
        profiles_sample_rate=env.float("SENTRY_PROFILES_SAMPLE_RATE", default=0.1),
        send_default_pii=False,
    )

# ---------------------------------------------------------------------------
# Logging — production should log WARNING+ to console (captured by platform)
# ---------------------------------------------------------------------------
LOGGING["root"]["level"] = "WARNING"  # noqa: F405

# ---------------------------------------------------------------------------
# Boot-time safety — raise ImproperlyConfigured before serving traffic
# ---------------------------------------------------------------------------
validate_production_settings(
    secret_key=SECRET_KEY,  # noqa: F405
    use_fake_payment_gateway=USE_FAKE_PAYMENT_GATEWAY,
    use_fake_communications=USE_FAKE_COMMUNICATIONS,
    razorpay_key_id=RAZORPAY_KEY_ID,  # noqa: F405
    razorpay_key_secret=RAZORPAY_KEY_SECRET,  # noqa: F405
    razorpay_webhook_secret=RAZORPAY_WEBHOOK_SECRET,  # noqa: F405
    whatsapp_token=WHATSAPP_TOKEN,  # noqa: F405
    whatsapp_phone_number_id=WHATSAPP_PHONE_NUMBER_ID,  # noqa: F405
    whatsapp_app_secret=WHATSAPP_APP_SECRET,  # noqa: F405
    whatsapp_verify_token=WHATSAPP_VERIFY_TOKEN,  # noqa: F405
    frontend_url=FRONTEND_URL,  # noqa: F405
    ip_hash_key=IP_HASH_KEY,  # noqa: F405
)
