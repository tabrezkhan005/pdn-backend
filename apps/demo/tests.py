"""STAGE 4: staging demo features — outbox, OTP visibility, simulate payment, URL conf."""

from __future__ import annotations

import importlib
import logging
import re

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.urls import NoReverseMatch, clear_url_caches, reverse, set_urlconf
from rest_framework.test import APIClient

from apps.accounts.otp import OTPService, WhatsAppOTPDelivery, get_otp_delivery
from apps.communications.clients import FakeEmailClient, FakeWhatsAppClient
from apps.communications.models import Message
from apps.demo.models import DemoOutboxEntry
from apps.fees.models import Allocation, Invoice, Payment
from config.settings.env_utils import (
    should_read_dotenv,
    validate_production_settings,
    validate_staging_settings,
)


def _prod_kwargs(**overrides):
    base = {
        "secret_key": "x" * 40,
        "use_fake_payment_gateway": False,
        "use_fake_communications": False,
        "razorpay_key_id": "rzp_live_x",
        "razorpay_key_secret": "secret",
        "razorpay_webhook_secret": "whsec",
        "whatsapp_token": "token",
        "whatsapp_phone_number_id": "123",
        "whatsapp_app_secret": "appsec",
        "whatsapp_verify_token": "verify",
        "frontend_url": "https://example.com",
        "ip_hash_key": "y" * 40,
    }
    base.update(overrides)
    return base


def _staging_kwargs(**overrides):
    base = {
        "secret_key": "x" * 40,
        "ip_hash_key": "y" * 40,
        "database_url": "postgres://u:p@localhost:5432/pdn",
        "redis_url": "redis://localhost:6379/0",
        "frontend_url": "https://demo.example.com",
        "use_fake_payment_gateway": True,
        "use_fake_communications": True,
    }
    base.update(overrides)
    return base


def test_should_not_read_dotenv_in_staging():
    assert (
        should_read_dotenv("config.settings.staging", env_file_exists=True) is False
    )


def test_production_rejects_both_fake_flags():
    with pytest.raises(ImproperlyConfigured, match="USE_FAKE_PAYMENT_GATEWAY"):
        validate_production_settings(**_prod_kwargs(use_fake_payment_gateway=True))
    with pytest.raises(ImproperlyConfigured, match="USE_FAKE_COMMUNICATIONS"):
        validate_production_settings(**_prod_kwargs(use_fake_communications=True))


def test_staging_allows_both_fake_flags():
    validate_staging_settings(**_staging_kwargs())
    validate_staging_settings(
        **_staging_kwargs(
            use_fake_payment_gateway=True, use_fake_communications=True
        )
    )


def test_staging_requires_core_secrets():
    with pytest.raises(ImproperlyConfigured, match="DATABASE_URL"):
        validate_staging_settings(**_staging_kwargs(database_url=""))
    with pytest.raises(ImproperlyConfigured, match="REDIS_URL"):
        validate_staging_settings(**_staging_kwargs(redis_url=""))
    with pytest.raises(ImproperlyConfigured, match="IP_HASH_KEY"):
        validate_staging_settings(**_staging_kwargs(ip_hash_key=""))


def test_staging_requires_providers_when_fakes_off():
    with pytest.raises(ImproperlyConfigured, match="RAZORPAY"):
        validate_staging_settings(
            **_staging_kwargs(use_fake_payment_gateway=False, razorpay_key_id="")
        )
    with pytest.raises(ImproperlyConfigured, match="WHATSAPP"):
        validate_staging_settings(
            **_staging_kwargs(use_fake_communications=False, whatsapp_token="")
        )


def test_module_demo_feature_flags():
    """Avoid importlib.reload of settings modules — that mutates the live process."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "config" / "settings"
    staging = (root / "staging.py").read_text(encoding="utf-8")
    production = (root / "production.py").read_text(encoding="utf-8")
    assert "DEMO_FEATURES_ENABLED = True" in staging
    assert "DEMO_FEATURES_ENABLED = False" in production


def _reload_urls():
    clear_url_caches()
    import config.urls as urls_mod

    importlib.reload(urls_mod)
    set_urlconf(urls_mod)
    return urls_mod


@pytest.fixture
def restore_urlconf():
    yield
    clear_url_caches()
    import config.urls as urls_mod

    importlib.reload(urls_mod)
    set_urlconf("config.urls")


@pytest.mark.django_db
def test_demo_urls_absent_when_disabled(settings, restore_urlconf):
    settings.DEMO_FEATURES_ENABLED = False
    _reload_urls()
    with pytest.raises(NoReverseMatch):
        reverse("demo-outbox")
    with pytest.raises(NoReverseMatch):
        reverse("demo-simulate-payment")


@pytest.mark.django_db
def test_demo_urls_present_when_enabled(settings, restore_urlconf):
    settings.DEMO_FEATURES_ENABLED = True
    _reload_urls()
    assert reverse("demo-outbox") == "/api/v1/demo/outbox/"
    assert reverse("demo-simulate-payment") == "/api/v1/demo/simulate-payment/"


@pytest.mark.django_db
def test_fake_clients_record_outbox_when_demo_enabled(settings):
    settings.DEMO_FEATURES_ENABLED = True
    FakeWhatsAppClient().send_template(
        to="+919876543210",
        template_name="class_reminder",
        language="en",
        components=[],
    )
    FakeEmailClient().send_email(
        to="parent@example.com",
        subject="fee_reminder",
        html_body="<p>Due soon</p>",
    )
    assert DemoOutboxEntry.objects.filter(kind="WHATSAPP", template_key="class_reminder").exists()
    assert DemoOutboxEntry.objects.filter(kind="EMAIL", template_key="fee_reminder").exists()


@pytest.mark.django_db
def test_fake_clients_skip_outbox_when_demo_disabled(settings):
    settings.DEMO_FEATURES_ENABLED = False
    FakeWhatsAppClient().send_template("x", "welcome", "en", [])
    assert DemoOutboxEntry.objects.count() == 0


@pytest.mark.django_db
def test_outbox_admin_only(settings, payment_setup, restore_urlconf):
    settings.DEMO_FEATURES_ENABLED = True
    _reload_urls()
    DemoOutboxEntry.objects.create(
        kind="EMAIL",
        template_key="receipt",
        recipient_masked="a***@example.com",
        status="SENT",
    )
    client = APIClient()
    # Unauthenticated
    assert client.get(reverse("demo-outbox")).status_code == 403
    # Guardian denied
    client.force_authenticate(user=payment_setup["guardian_user"])
    assert client.get(reverse("demo-outbox")).status_code == 403
    # Admin OK
    client.force_authenticate(user=payment_setup["admin"])
    resp = client.get(reverse("demo-outbox"))
    assert resp.status_code == 200
    assert resp.data["count"] >= 1
    assert resp.data["results"][0]["template_key"] == "receipt"


@pytest.mark.django_db
def test_demo_otp_visible_in_outbox_when_staging(settings, payment_setup, restore_urlconf):
    settings.DEMO_FEATURES_ENABLED = True
    settings.DEBUG = False
    _reload_urls()
    phone = payment_setup["guardian_user"].phone or "+919999000001"
    payment_setup["guardian_user"].phone = phone
    payment_setup["guardian_user"].save(update_fields=["phone"])

    delivery = get_otp_delivery()
    assert delivery.__class__.__name__ == "DemoOTPDelivery"
    OTPService.generate_and_send(phone)

    entry = DemoOutboxEntry.objects.filter(kind="OTP").first()
    assert entry is not None
    assert re.fullmatch(r"\d{6}", entry.otp_code)

    client = APIClient()
    client.force_authenticate(user=payment_setup["admin"])
    resp = client.get(reverse("demo-outbox"))
    otp_rows = [r for r in resp.data["results"] if r["kind"] == "OTP"]
    assert otp_rows
    assert otp_rows[0]["otp_code"] == entry.otp_code


@pytest.mark.django_db
def test_otp_not_in_messages_or_logs_under_production_path(
    settings, payment_setup, caplog
):
    """Production-like delivery: no OTP in Message.variables and no OTP in logs."""
    settings.DEMO_FEATURES_ENABLED = False
    settings.DEBUG = False
    settings.USE_FAKE_COMMUNICATIONS = True

    phone = payment_setup["guardian_user"].phone or "+919999000002"
    payment_setup["guardian_user"].phone = phone
    payment_setup["guardian_user"].save(update_fields=["phone"])

    # Force production delivery path explicitly
    delivery = WhatsAppOTPDelivery()
    assert get_otp_delivery().__class__.__name__ != "DemoOTPDelivery"

    with caplog.at_level(logging.DEBUG):
        # Capture the OTP by generating ourselves then sending via WhatsApp path
        otp = "424242"
        from django.contrib.auth.hashers import make_password
        from django.core.cache import cache

        cache.set(f"otp_hash_{phone}", make_password(otp), timeout=300)
        cache.set(f"otp_attempts_{phone}", 0, timeout=300)
        delivery.send_otp(phone, otp)

    for msg in Message.objects.all():
        blob = str(msg.variables)
        assert otp not in blob
        assert not re.search(r"\b\d{6}\b", blob)

    for record in caplog.records:
        assert otp not in record.getMessage()

    assert DemoOutboxEntry.objects.filter(kind="OTP").count() == 0


@pytest.mark.django_db
def test_simulate_payment_drives_webhook_path(
    settings, payment_setup, restore_urlconf
):
    settings.DEMO_FEATURES_ENABLED = True
    settings.USE_FAKE_PAYMENT_GATEWAY = True
    _reload_urls()

    from apps.fees.gateways import reset_fake_gateway

    reset_fake_gateway()

    invoice = payment_setup["invoice"]
    client = APIClient()
    client.force_authenticate(user=payment_setup["guardian_user"])

    from unittest.mock import patch

    from apps.fees.models import Receipt

    with patch("apps.fees.tasks.generate_receipt_task.delay"):
        resp = client.post(
            reverse("demo-simulate-payment"),
            {
                "student_id": str(payment_setup["student"].id),
                "invoice_ids": [str(invoice.id)],
            },
            format="json",
        )

    assert resp.status_code == 200, resp.data
    assert resp.data["status"] == Payment.Status.CAPTURED
    assert resp.data.get("receipt_id") or resp.data.get("receipt_number")
    assert Receipt.objects.filter(payment_id=resp.data["id"]).count() == 1

    invoice.refresh_from_db()
    assert invoice.balance_paise == 0
    assert invoice.status == Invoice.Status.PAID
    assert Allocation.objects.filter(payment_id=resp.data["id"]).exists()


@pytest.mark.django_db
def test_simulate_payment_404_when_demo_disabled(
    settings, payment_setup, restore_urlconf
):
    settings.DEMO_FEATURES_ENABLED = False
    _reload_urls()
    # URL absent — reverse fails; also ensure view path not mounted
    with pytest.raises(NoReverseMatch):
        reverse("demo-simulate-payment")
