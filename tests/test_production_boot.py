"""STAGE 3: production boot checks and dotenv isolation."""

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.urls import reverse
from rest_framework.test import APIClient

from config.settings.env_utils import should_read_dotenv, validate_production_settings


def _valid_kwargs(**overrides):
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


def test_should_not_read_dotenv_in_production():
    assert (
        should_read_dotenv(
            "config.settings.production", env_file_exists=True
        )
        is False
    )


def test_should_not_read_dotenv_in_staging():
    assert (
        should_read_dotenv("config.settings.staging", env_file_exists=True)
        is False
    )


def test_should_read_dotenv_in_local_when_file_exists(monkeypatch):
    monkeypatch.delenv("DJANGO_READ_DOTENV", raising=False)
    assert (
        should_read_dotenv("config.settings.local", env_file_exists=True) is True
    )
    assert (
        should_read_dotenv("config.settings.local", env_file_exists=False) is False
    )


def test_dotenv_explicit_override(monkeypatch):
    monkeypatch.setenv("DJANGO_READ_DOTENV", "0")
    assert should_read_dotenv("config.settings.local", env_file_exists=True) is False
    monkeypatch.setenv("DJANGO_READ_DOTENV", "1")
    assert (
        should_read_dotenv("config.settings.production", env_file_exists=True) is True
    )


def test_production_rejects_empty_secret():
    with pytest.raises(ImproperlyConfigured, match="RAZORPAY_WEBHOOK_SECRET"):
        validate_production_settings(**_valid_kwargs(razorpay_webhook_secret=""))


def test_production_rejects_empty_whatsapp_secret():
    with pytest.raises(ImproperlyConfigured, match="WHATSAPP_APP_SECRET"):
        validate_production_settings(**_valid_kwargs(whatsapp_app_secret=""))


def test_production_rejects_fake_payment_flag():
    with pytest.raises(ImproperlyConfigured, match="USE_FAKE_PAYMENT_GATEWAY"):
        validate_production_settings(**_valid_kwargs(use_fake_payment_gateway=True))


def test_production_rejects_fake_communications_flag():
    with pytest.raises(ImproperlyConfigured, match="USE_FAKE_COMMUNICATIONS"):
        validate_production_settings(**_valid_kwargs(use_fake_communications=True))


def test_production_rejects_placeholder_secret():
    with pytest.raises(ImproperlyConfigured, match="DJANGO_SECRET_KEY"):
        validate_production_settings(
            **_valid_kwargs(secret_key="collectstatic-placeholder")
        )


def test_production_accepts_valid_config():
    validate_production_settings(**_valid_kwargs())


def test_production_rejects_empty_ip_hash_key():
    with pytest.raises(ImproperlyConfigured, match="IP_HASH_KEY"):
        validate_production_settings(**_valid_kwargs(ip_hash_key=""))


def test_production_rejects_ip_hash_key_equal_to_secret():
    sk = "z" * 40
    with pytest.raises(ImproperlyConfigured, match="IP_HASH_KEY must not reuse"):
        validate_production_settings(**_valid_kwargs(secret_key=sk, ip_hash_key=sk))


@pytest.mark.django_db
def test_razorpay_webhook_rejects_empty_secret(settings):
    settings.RAZORPAY_WEBHOOK_SECRET = ""
    client = APIClient()
    resp = client.post(
        reverse("razorpay-webhook"),
        b"{}",
        content_type="application/json",
        HTTP_X_RAZORPAY_SIGNATURE="x",
    )
    assert resp.status_code == 503


@pytest.mark.django_db
def test_whatsapp_webhook_rejects_empty_app_secret(settings):
    settings.WHATSAPP_APP_SECRET = ""
    client = APIClient()
    resp = client.post(
        reverse("whatsapp-webhook"),
        b"{}",
        content_type="application/json",
        HTTP_X_HUB_SIGNATURE_256="sha256=abc",
    )
    assert resp.status_code == 503


@pytest.mark.django_db
def test_whatsapp_verify_rejects_empty_token(settings):
    settings.WHATSAPP_VERIFY_TOKEN = ""
    client = APIClient()
    resp = client.get(
        reverse("whatsapp-webhook"),
        {"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "123"},
    )
    assert resp.status_code == 503
