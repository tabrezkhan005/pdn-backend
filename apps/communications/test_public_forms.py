"""Public enquiry/contact honeypot + throttles + DPDP consent."""

import pytest
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APIClient

from apps.communications.models import AdmissionEnquiry, ContactMessage
from apps.communications.throttles import ContactRateThrottle, EnquiryRateThrottle


@pytest.fixture(autouse=True)
def _clear_throttle_cache():
    cache.clear()
    yield
    cache.clear()


def _enquiry_payload(**overrides):
    data = {
        "student_name": "A",
        "parent_name": "B",
        "email": "a@example.com",
        "phone": "+919111111111",
        "consent_given": True,
        "website": "",
    }
    data.update(overrides)
    return data


def _contact_payload(**overrides):
    data = {
        "name": "Bot",
        "email": "b@example.com",
        "subject": "Hi",
        "message": "hello",
        "consent_given": True,
        "website": "",
    }
    data.update(overrides)
    return data


@pytest.mark.django_db
def test_enquiry_honeypot_silently_drops(settings):
    settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["enquiry"] = "100/minute"
    client = APIClient()
    url = reverse("enquiry-list")

    resp = client.post(
        url,
        _enquiry_payload(website="http://spam.example"),
        format="json",
    )
    assert resp.status_code == 201
    assert AdmissionEnquiry.objects.count() == 0

    resp = client.post(
        url,
        _enquiry_payload(phone="+919111111112"),
        format="json",
    )
    assert resp.status_code == 201
    assert AdmissionEnquiry.objects.count() == 1


@pytest.mark.django_db
def test_contact_honeypot_silently_drops(settings):
    settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["contact"] = "100/minute"
    client = APIClient()
    url = reverse("contact-list")

    resp = client.post(
        url,
        _contact_payload(website="filled"),
        format="json",
    )
    assert resp.status_code == 201
    assert ContactMessage.objects.count() == 0


@pytest.mark.django_db
def test_enquiry_throttle_per_ip(settings):
    EnquiryRateThrottle.rate = "2/minute"
    try:
        client = APIClient()
        url = reverse("enquiry-list")
        payload = _enquiry_payload(phone="+919111111113")

        assert client.post(url, payload, format="json").status_code == 201
        payload["phone"] = "+919111111114"
        assert client.post(url, payload, format="json").status_code == 201
        payload["phone"] = "+919111111115"
        assert client.post(url, payload, format="json").status_code == 429
    finally:
        EnquiryRateThrottle.rate = None


@pytest.mark.django_db
def test_contact_throttle_per_ip(settings):
    ContactRateThrottle.rate = "2/minute"
    try:
        client = APIClient()
        url = reverse("contact-list")
        payload = _contact_payload()

        assert client.post(url, payload, format="json").status_code == 201
        assert (
            client.post(
                url, {**payload, "email": "c2@example.com"}, format="json"
            ).status_code
            == 201
        )
        assert (
            client.post(
                url, {**payload, "email": "c3@example.com"}, format="json"
            ).status_code
            == 429
        )
    finally:
        ContactRateThrottle.rate = None
