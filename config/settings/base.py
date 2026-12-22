"""
Base Django settings for Perin Devi Natyalayam.

Settings common to all environments. Environment-specific overrides
live in local.py and production.py.
"""

import os
from datetime import timedelta
from pathlib import Path

import environ
from celery.schedules import crontab

from config.settings.env_utils import dotenv_path, should_read_dotenv

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent.parent  # repo root
ROOT_DIR = BASE_DIR

# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
env = environ.Env(
    DJANGO_DEBUG=(bool, False),
    DJANGO_ALLOWED_HOSTS=(list, []),
    CORS_ALLOWED_ORIGINS=(list, []),
    CSRF_TRUSTED_ORIGINS=(list, []),
    SENTRY_DSN=(str, ""),
    FRONTEND_URL=(str, "http://localhost:3000"),
    CERTIFICATE_PUBLIC_SHOW_STUDENT_NAME=(bool, False),
    SCHOOL_NAME=(str, "Perin Devi Natyalayam"),
    USE_FAKE_PAYMENT_GATEWAY=(bool, False),
    USE_FAKE_COMMUNICATIONS=(bool, False),
    RAZORPAY_KEY_ID=(str, ""),
    RAZORPAY_KEY_SECRET=(str, ""),
    RAZORPAY_WEBHOOK_SECRET=(str, ""),
    WHATSAPP_TOKEN=(str, ""),
    WHATSAPP_PHONE_NUMBER_ID=(str, ""),
    WHATSAPP_BUSINESS_ACCOUNT_ID=(str, ""),
    WHATSAPP_APP_SECRET=(str, ""),
    WHATSAPP_VERIFY_TOKEN=(str, ""),
    WHATSAPP_API_VERSION=(str, "v21.0"),
    EMAIL_BACKEND=(str, "django.core.mail.backends.smtp.EmailBackend"),
    EMAIL_HOST=(str, ""),
    EMAIL_PORT=(int, 587),
    EMAIL_USE_TLS=(bool, True),
    EMAIL_HOST_USER=(str, ""),
    EMAIL_HOST_PASSWORD=(str, ""),
    DEFAULT_FROM_EMAIL=(str, "noreply@perindevinatyalayam.com"),
    ANYMAIL_WEBHOOK_SECRET=(str, ""),
    FIREBASE_CREDENTIALS_FILE=(str, ""),
    FIREBASE_CREDENTIALS_JSON=(str, ""),
    AWS_ACCESS_KEY_ID=(str, ""),
    AWS_SECRET_ACCESS_KEY=(str, ""),
    AWS_STORAGE_BUCKET_NAME=(str, ""),
    AWS_S3_ENDPOINT_URL=(str, ""),
    AWS_S3_REGION_NAME=(str, "ap-south-1"),
    AWS_S3_CUSTOM_DOMAIN=(str, ""),
    IP_HASH_KEY=(str, ""),
    PUBLIC_CONSENT_TEXT_VERSION=(str, "consent-2026-11-30"),
    PUBLIC_PRIVACY_POLICY_VERSION=(str, "privacy-2026-11-30"),
    ENQUIRY_RETENTION_DAYS=(int, 365),
    CONTACT_RETENTION_DAYS=(int, 365),
    DEMO_BOOKING_ALERT_EMAIL=(str, ""),
)

# .env files are for local/dev only. Production must use process environment
# (Railway/etc.) so a stray .env cannot silently supply secrets.
_env_file = dotenv_path(BASE_DIR)
if should_read_dotenv(env_file_exists=_env_file.is_file()):
    env.read_env(str(_env_file))

# ---------------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------------
SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env("DJANGO_DEBUG")
ALLOWED_HOSTS = env("DJANGO_ALLOWED_HOSTS")

# Staging sets True; production forces False. Demo URLs mount only when True.
DEMO_FEATURES_ENABLED = False

# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "rest_framework",
    "corsheaders",
    "drf_spectacular",
    "django_celery_beat",
    "anymail",
    "rest_framework_simplejwt.token_blacklist",
]

LOCAL_APPS = [
    "apps.accounts",
    "apps.academics",
    "apps.attendance",
    "apps.fees",
    "apps.communications",
    "apps.content",
    "apps.analytics",  # Phase 6 stub — intentionally empty
    "apps.demo",  # staging outbox / simulate-pay; URLs gated by DEMO_FEATURES_ENABLED
    "apps.ops",  # admin operations API
    "apps.lms",  # lessons + quizzes
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# ---------------------------------------------------------------------------
# URLs & WSGI
# ---------------------------------------------------------------------------
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
DATABASES = {
    "default": env.db("DATABASE_URL", default="postgres://pdn:pdn@localhost:5432/pdn"),
}
DATABASES["default"]["ATOMIC_REQUESTS"] = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------------------
# Internationalization
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static files
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

# ---------------------------------------------------------------------------
# Media files
# ---------------------------------------------------------------------------
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
# Upload limits for gallery / events / faculty / testimonials (D8).
MEDIA_IMAGE_MAX_BYTES = env.int("MEDIA_IMAGE_MAX_BYTES", default=5 * 1024 * 1024)
MEDIA_IMAGE_MAX_DIMENSION = env.int("MEDIA_IMAGE_MAX_DIMENSION", default=4096)
# STAGE 1 consent unpublish report (IDs/titles only). Override in tests.
CONSENT_UNPUBLISH_REPORT_PATH = env(
    "CONSENT_UNPUBLISH_REPORT_PATH",
    default=str(ROOT_DIR / "docs" / "consent_unpublish_stage1.csv"),
)

# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticatedOrReadOnly",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "60/minute",
        "user": "120/minute",
        "enquiry": "10/hour",
        "contact": "10/hour",
        "demo_booking": "5/hour",
        "password_reset": "8/hour",
    },
}

# Mobile app bearer tokens. Refresh tokens rotate and the old one is blacklisted.
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=30),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

# Firebase service-account JSON path for FCM push. Empty disables sending (logs only).
FIREBASE_CREDENTIALS_FILE = env("FIREBASE_CREDENTIALS_FILE", default="")
# Railway-friendly alternative: the service-account JSON itself, not a file path.
FIREBASE_CREDENTIALS_JSON = env("FIREBASE_CREDENTIALS_JSON", default="")

# Public certificate verification — student names off by default (admin/env toggle).
CERTIFICATE_PUBLIC_SHOW_STUDENT_NAME = env("CERTIFICATE_PUBLIC_SHOW_STUDENT_NAME")
SCHOOL_NAME = env("SCHOOL_NAME")

# ---------------------------------------------------------------------------
# Public form consent / DPDP (STAGE 2)
# ---------------------------------------------------------------------------
# Dedicated HMAC key for consent IP hashing — never reuse DJANGO_SECRET_KEY.
# Required in production. Rotation: new key → new hashes only; old digests stay opaque.
IP_HASH_KEY = env("IP_HASH_KEY")
PUBLIC_CONSENT_TEXT_VERSION = env("PUBLIC_CONSENT_TEXT_VERSION")
PUBLIC_PRIVACY_POLICY_VERSION = env("PUBLIC_PRIVACY_POLICY_VERSION")
# Unconverted enquiries + contact messages only. ENROLLED / admitted student PII
# is governed by student/guardian records, not this retention window.
ENQUIRY_RETENTION_DAYS = env("ENQUIRY_RETENTION_DAYS")
CONTACT_RETENTION_DAYS = env("CONTACT_RETENTION_DAYS")
DEMO_BOOKING_ALERT_EMAIL = env("DEMO_BOOKING_ALERT_EMAIL")

# ---------------------------------------------------------------------------
# Payments (Razorpay)
# ---------------------------------------------------------------------------
RAZORPAY_KEY_ID = env("RAZORPAY_KEY_ID")
RAZORPAY_KEY_SECRET = env("RAZORPAY_KEY_SECRET")
RAZORPAY_WEBHOOK_SECRET = env("RAZORPAY_WEBHOOK_SECRET")
USE_FAKE_PAYMENT_GATEWAY = env("USE_FAKE_PAYMENT_GATEWAY")

# ---------------------------------------------------------------------------
# Communications (Meta WhatsApp Cloud API + email)
# ---------------------------------------------------------------------------
WHATSAPP_TOKEN = env("WHATSAPP_TOKEN")
WHATSAPP_PHONE_NUMBER_ID = env("WHATSAPP_PHONE_NUMBER_ID")
WHATSAPP_BUSINESS_ACCOUNT_ID = env("WHATSAPP_BUSINESS_ACCOUNT_ID")
WHATSAPP_APP_SECRET = env("WHATSAPP_APP_SECRET")
WHATSAPP_VERIFY_TOKEN = env("WHATSAPP_VERIFY_TOKEN")
WHATSAPP_API_VERSION = env("WHATSAPP_API_VERSION")
USE_FAKE_COMMUNICATIONS = env("USE_FAKE_COMMUNICATIONS")

EMAIL_BACKEND = env("EMAIL_BACKEND")
EMAIL_HOST = env("EMAIL_HOST")
EMAIL_PORT = env("EMAIL_PORT")
EMAIL_USE_TLS = env("EMAIL_USE_TLS")
EMAIL_HOST_USER = env("EMAIL_HOST_USER")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL")

# django-anymail (Amazon SES). Webhook: /api/communications/anymail/amazon_ses/
ANYMAIL = {
    "WEBHOOK_SECRET": env("ANYMAIL_WEBHOOK_SECRET"),
    "AMAZON_SES_CLIENT_PARAMS": {
        "region_name": env("AWS_S3_REGION_NAME"),
    },
}

# ---------------------------------------------------------------------------
# Storage (S3-compatible — activated in production when AWS_ACCESS_KEY_ID set)
# ---------------------------------------------------------------------------
AWS_ACCESS_KEY_ID = env("AWS_ACCESS_KEY_ID")
AWS_SECRET_ACCESS_KEY = env("AWS_SECRET_ACCESS_KEY")
AWS_STORAGE_BUCKET_NAME = env("AWS_STORAGE_BUCKET_NAME")
AWS_S3_ENDPOINT_URL = env("AWS_S3_ENDPOINT_URL") or None
AWS_S3_REGION_NAME = env("AWS_S3_REGION_NAME")
AWS_S3_CUSTOM_DOMAIN = env("AWS_S3_CUSTOM_DOMAIN") or None

# ---------------------------------------------------------------------------
# drf-spectacular (OpenAPI)
# ---------------------------------------------------------------------------
SPECTACULAR_SETTINGS = {
    "TITLE": "Perin Devi Natyalayam API",
    "DESCRIPTION": "API for the PDN website and student portal.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    # Canonical surface only; unversioned aliases stay mounted for one release
    # but are omitted from the published schema.
    "SCHEMA_PATH_PREFIX": r"/api/v1/",
    "PREPROCESSING_HOOKS": ["config.spectacular.filter_v1_endpoints"],
}

# ---------------------------------------------------------------------------
# CORS & CSRF
# ---------------------------------------------------------------------------
CORS_ALLOWED_ORIGINS = env("CORS_ALLOWED_ORIGINS")
CORS_ALLOW_CREDENTIALS = True

CSRF_TRUSTED_ORIGINS = env("CSRF_TRUSTED_ORIGINS")

# Cookie settings — overridden in production.py for secure cookies
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False  # Frontend JS needs to read CSRF token
CSRF_COOKIE_SAMESITE = "Lax"

# ---------------------------------------------------------------------------
# Celery
# ---------------------------------------------------------------------------
REDIS_URL = env("REDIS_URL", default="redis://localhost:6379/0")
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default=REDIS_URL)
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", default=REDIS_URL)
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = "Asia/Kolkata"
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"
# Prefer a single beat instance (Railway: one beat service, replicas=1).
# Money tasks also take Redis locks so a duplicate beat cannot double-run work.
CELERY_BEAT_SCHEDULE = {
    "daily-payment-reconciliation": {
        "task": "apps.fees.tasks.run_daily_reconciliation_task",
        "schedule": crontab(hour=3, minute=15),
    },
    "daily-generate-recurring-invoices": {
        "task": "apps.fees.tasks.generate_recurring_invoices",
        "schedule": crontab(hour=2, minute=0),
    },
    "daily-apply-late-fees": {
        "task": "apps.fees.tasks.apply_late_fees_task",
        "schedule": crontab(hour=2, minute=30),
    },
    "celery-worker-heartbeat": {
        "task": "apps.fees.tasks.celery_worker_heartbeat",
        "schedule": crontab(minute="*/2"),
    },
    # STAGE 2: weekly dry-run retention report (AuditLog only). Change kwargs to
    # {"dry_run": False} only after an explicit ops decision — never auto-execute.
    "weekly-enquiry-retention-dry-run": {
        "task": "apps.communications.tasks.purge_enquiries_retention_task",
        "schedule": crontab(hour=4, minute=30, day_of_week=1),
        "kwargs": {"dry_run": True},
    },
}

# ---------------------------------------------------------------------------
# Frontend URL (for emails, links, etc.)
# ---------------------------------------------------------------------------
FRONTEND_URL = env("FRONTEND_URL")

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {module} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO"),
            "propagate": False,
        },
    },
}
