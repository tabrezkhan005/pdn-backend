"""STAGE 2: DPDP consent on public forms + retention command."""

from datetime import timedelta

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog
from apps.communications.consent import hash_client_ip
from apps.communications.models import AdmissionEnquiry, ContactMessage
from apps.communications.retention import REDACTED, REDACTED_PHONE


@pytest.fixture
def api(settings):
    settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["enquiry"] = "100/minute"
    settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["contact"] = "100/minute"
    return APIClient()


@pytest.mark.django_db
def test_enquiry_requires_consent(api):
    url = reverse("enquiry-list")
    resp = api.post(
        url,
        {
            "student_name": "A",
            "phone": "+919111111201",
            "consent_given": False,
        },
        format="json",
    )
    assert resp.status_code == 400
    assert "consent_given" in resp.json()
    assert AdmissionEnquiry.objects.count() == 0

    resp = api.post(
        url,
        {"student_name": "A", "phone": "+919111111202"},
        format="json",
    )
    assert resp.status_code == 400
    assert AdmissionEnquiry.objects.count() == 0


@pytest.mark.django_db
def test_enquiry_consent_sets_server_fields_and_hashes_ip(api, settings):
    settings.IP_HASH_KEY = "unit-test-ip-hash-key-32chars!!"
    url = reverse("enquiry-list")
    resp = api.post(
        url,
        {
            "student_name": "Child",
            "parent_name": "Parent",
            "email": "p@example.com",
            "phone": "+919111111203",
            "consent_given": True,
        },
        format="json",
        REMOTE_ADDR="203.0.113.10",
    )
    assert resp.status_code == 201
    body = resp.json()
    assert "consent_ip_hash" not in body
    assert "consent_given" not in body  # write_only

    enquiry = AdmissionEnquiry.objects.get()
    assert enquiry.consent_given is True
    assert enquiry.consent_given_at is not None
    assert enquiry.consent_text_version == settings.PUBLIC_CONSENT_TEXT_VERSION
    assert enquiry.privacy_policy_version == settings.PUBLIC_PRIVACY_POLICY_VERSION
    assert enquiry.consent_ip_hash == hash_client_ip("203.0.113.10")
    assert "203.0.113.10" not in enquiry.consent_ip_hash


@pytest.mark.django_db
def test_existing_enquiry_rows_keep_unknown_consent():
    e = AdmissionEnquiry.objects.create(
        student_name="Legacy",
        phone="+919111111204",
    )
    e.refresh_from_db()
    assert e.consent_given is None


@pytest.mark.django_db
def test_contact_requires_consent(api):
    url = reverse("contact-list")
    resp = api.post(
        url,
        {
            "name": "N",
            "email": "n@example.com",
            "subject": "S",
            "message": "M",
            "consent_given": False,
        },
        format="json",
    )
    assert resp.status_code == 400
    assert ContactMessage.objects.count() == 0


@pytest.mark.django_db
def test_no_enquiry_list_or_detail_on_public_api(api):
    AdmissionEnquiry.objects.create(student_name="Secret", phone="+919111111205")
    list_url = reverse("enquiry-list")
    assert api.get(list_url).status_code == 405
    # Ensure content public GETs do not embed enquiry PII
    gallery = api.get("/api/v1/content/gallery/")
    assert gallery.status_code == 200
    raw = gallery.content.decode()
    assert "Secret" not in raw
    assert "+919111111205" not in raw


@pytest.mark.django_db
def test_purge_enquiries_dry_run_changes_nothing(settings):
    settings.ENQUIRY_RETENTION_DAYS = 30
    settings.CONTACT_RETENTION_DAYS = 30
    old = timezone.now() - timedelta(days=40)
    e = AdmissionEnquiry.objects.create(
        student_name="Old Kid",
        phone="+919111111206",
        message="keep me on dry-run",
        status="NEW",
    )
    AdmissionEnquiry.objects.filter(pk=e.pk).update(created_at=old)
    c = ContactMessage.objects.create(
        name="Old Contact",
        email="old@example.com",
        subject="Hi",
        message="body",
    )
    ContactMessage.objects.filter(pk=c.pk).update(created_at=old)

    call_command("purge_enquiries", "--dry-run")
    e.refresh_from_db()
    c.refresh_from_db()
    assert e.student_name == "Old Kid"
    assert e.message == "keep me on dry-run"
    assert c.name == "Old Contact"
    assert AuditLog.objects.filter(action="communications.retention_dry_run").exists()


@pytest.mark.django_db
def test_purge_enquiries_execute_anonymizes_unconverted_only(settings):
    settings.ENQUIRY_RETENTION_DAYS = 30
    settings.CONTACT_RETENTION_DAYS = 30
    old = timezone.now() - timedelta(days=40)
    stale = AdmissionEnquiry.objects.create(
        student_name="Stale",
        phone="+919111111207",
        email="s@example.com",
        message="pii",
        status="NEW",
    )
    enrolled = AdmissionEnquiry.objects.create(
        student_name="Enrolled Child",
        phone="+919111111208",
        status="ENROLLED",
    )
    AdmissionEnquiry.objects.filter(pk__in=[stale.pk, enrolled.pk]).update(created_at=old)

    call_command("purge_enquiries", "--execute")
    stale.refresh_from_db()
    enrolled.refresh_from_db()
    assert stale.student_name == REDACTED
    assert stale.phone == REDACTED_PHONE
    assert stale.message == ""
    assert stale.status == "CLOSED"
    assert enrolled.student_name == "Enrolled Child"
    assert AuditLog.objects.filter(action="communications.retention_execute").exists()


@pytest.mark.django_db
def test_purge_enquiries_requires_dry_run_or_execute():
    with pytest.raises(CommandError, match="exactly one"):
        call_command("purge_enquiries")
