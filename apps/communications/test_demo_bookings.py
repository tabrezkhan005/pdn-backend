"""STAGE 4: demo booking public create, confirm notify, permissions."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.academics.models import Branch, Course
from apps.accounts.models import AuditLog, User
from apps.communications.demo_bookings import confirm_demo_booking, create_demo_booking
from apps.communications.models import (
    AdmissionEnquiry,
    DemoBooking,
    Message,
    MessageTemplate,
)
from apps.communications.throttles import DemoBookingRateThrottle


@pytest.fixture(autouse=True)
def _clear_throttle_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def demo_setup(db, settings):
    settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["demo_booking"] = "100/minute"
    settings.DEMO_BOOKING_ALERT_EMAIL = "ops@example.com"
    admin = User.objects.create_user(
        username="opsadmin",
        email="ops@example.com",
        password="x",
        role=User.Role.ADMIN,
    )
    course = Course.objects.create(
        title="Bharatanatyam",
        slug="bharatanatyam",
        description="d",
        duration="1 year",
        is_active=True,
    )
    branch = Branch.objects.create(
        name="Guntur",
        slug="guntur",
        code="GNT",
        address="A",
        phone="+910000000001",
        is_active=True,
    )
    return {"admin": admin, "course": course, "branch": branch}


def _future_date(days=7):
    return timezone.localdate() + timedelta(days=days)


def _payload(demo_setup, **overrides):
    data = {
        "student_name": "Child A",
        "parent_name": "Parent A",
        "email": "parent@example.com",
        "phone": "+919888877766",
        "course": "bharatanatyam",
        "branch": "guntur",
        "preferred_date": str(_future_date()),
        "preferred_time_band": "MORNING",
        "alternative_note": "",
        "consent_given": True,
        "website": "",
    }
    data.update(overrides)
    return data


@pytest.mark.django_db
def test_demo_booking_create_requested_not_auto_confirmed(demo_setup):
    client = APIClient()
    url = reverse("demo-booking-list")
    with patch("apps.communications.demo_bookings.notify") as mock_notify:
        mock_notify.return_value = None
        resp = client.post(url, _payload(demo_setup), format="json")
    assert resp.status_code == 201
    body = resp.json()
    assert set(body.keys()) == {"id", "status"}
    assert body["status"] == DemoBooking.Status.REQUESTED
    booking = DemoBooking.objects.get(pk=body["id"])
    assert booking.status == DemoBooking.Status.REQUESTED
    assert booking.confirmed_slot_at is None
    assert AdmissionEnquiry.objects.filter(pk=booking.enquiry_id).exists()


@pytest.mark.django_db
def test_demo_booking_validation_and_consent(demo_setup):
    client = APIClient()
    url = reverse("demo-booking-list")

    past = client.post(
        url,
        _payload(demo_setup, preferred_date=str(timezone.localdate())),
        format="json",
    )
    assert past.status_code == 400

    far = client.post(
        url,
        _payload(demo_setup, preferred_date=str(_future_date(61))),
        format="json",
    )
    assert far.status_code == 400

    no_consent = client.post(
        url, _payload(demo_setup, consent_given=False), format="json"
    )
    assert no_consent.status_code == 400
    assert DemoBooking.objects.count() == 0


@pytest.mark.django_db
def test_demo_booking_honeypot_and_throttle(demo_setup, settings):
    client = APIClient()
    url = reverse("demo-booking-list")
    with patch("apps.communications.demo_bookings.notify"):
        resp = client.post(
            url, _payload(demo_setup, website="http://bot"), format="json"
        )
    assert resp.status_code == 201
    assert DemoBooking.objects.count() == 0

    cache.clear()
    DemoBookingRateThrottle.rate = "2/minute"
    try:
        with patch("apps.communications.demo_bookings.notify"):
            assert client.post(url, _payload(demo_setup), format="json").status_code == 201
            assert (
                client.post(
                    url, _payload(demo_setup, phone="+919888877767"), format="json"
                ).status_code
                == 201
            )
            assert (
                client.post(
                    url, _payload(demo_setup, phone="+919888877768"), format="json"
                ).status_code
                == 429
            )
    finally:
        DemoBookingRateThrottle.rate = None


@pytest.mark.django_db
def test_public_api_exposes_no_other_bookings(demo_setup):
    client = APIClient()
    with patch("apps.communications.demo_bookings.notify"):
        created = client.post(
            reverse("demo-booking-list"), _payload(demo_setup), format="json"
        ).json()
    booking_id = created["id"]
    # Create-only viewset: no list, no detail route for others' bookings.
    assert client.get(reverse("demo-booking-list")).status_code == 405
    assert client.get(f"/api/v1/communications/demo-bookings/{booking_id}/").status_code == 404


@pytest.mark.django_db
def test_confirm_sends_email_and_suppresses_unapproved_whatsapp(demo_setup, settings):
    settings.USE_FAKE_COMMUNICATIONS = False
    booking = create_demo_booking(
        enquiry_data={
            "student_name": "Child",
            "parent_name": "Parent",
            "email": "guardian@example.com",
            "phone": "+919700011122",
            "consent_given": True,
            "consent_text_version": "c",
            "privacy_policy_version": "p",
            "consent_given_at": timezone.now(),
            "consent_ip_hash": "abc",
        },
        course=demo_setup["course"],
        branch=demo_setup["branch"],
        preferred_date=_future_date(),
        preferred_time_band=DemoBooking.TimeBand.EVENING,
    )
    # Admin alert may have been attempted; clear messages for assert focus
    Message.objects.all().delete()

    slot = timezone.now() + timedelta(days=3)
    with patch("apps.communications.tasks.send_message_task.delay"):
        confirm_demo_booking(
            booking=booking,
            confirmed_slot_at=slot,
            actor=demo_setup["admin"],
        )

    booking.refresh_from_db()
    assert booking.status == DemoBooking.Status.CONFIRMED
    assert booking.confirmed_slot_at == slot

    wa = Message.objects.filter(
        template_key="demo_booking_confirmed",
        channel=MessageTemplate.Channel.WHATSAPP,
    ).get()
    assert wa.status == Message.Status.SUPPRESSED
    assert wa.error_detail == "template not approved"

    email = Message.objects.filter(
        template_key="demo_booking_confirmed",
        channel=MessageTemplate.Channel.EMAIL,
    ).get()
    assert email.status == Message.Status.QUEUED

    # Idempotency: second confirm notify key does not duplicate email
    with patch("apps.communications.tasks.send_message_task.delay"):
        confirm_demo_booking(
            booking=booking,
            confirmed_slot_at=slot,
            actor=demo_setup["admin"],
        )
    assert (
        Message.objects.filter(
            template_key="demo_booking_confirmed",
            channel=MessageTemplate.Channel.EMAIL,
        ).count()
        == 1
    )
    assert AuditLog.objects.filter(action="demo_booking.status_changed").exists()

    wa_tmpl = MessageTemplate.objects.get(
        key="demo_booking_confirmed", channel=MessageTemplate.Channel.WHATSAPP
    )
    assert wa_tmpl.approval_status == MessageTemplate.ApprovalStatus.DRAFT


@pytest.mark.django_db
def test_admin_permission_required_for_staff_confirm_path(demo_setup):
    """Staff without ADMIN role cannot use IsAdmin-protected endpoints; confirm is service-level."""
    staff = User.objects.create_user(
        username="staff1", email="s@example.com", password="x", role=User.Role.STAFF
    )
    client = APIClient()
    client.force_authenticate(user=staff)
    # Demo bookings have no public retrieve; admin UI is Django admin (staff flag).
    # Ensure create-only API rejects authenticated list too.
    assert client.get(reverse("demo-booking-list")).status_code == 405


@pytest.mark.django_db
def test_admin_alert_notify_idempotency(demo_setup):
    with patch("apps.communications.services.send_message_task.delay"):
        booking = create_demo_booking(
            enquiry_data={
                "student_name": "C",
                "parent_name": "P",
                "email": "p2@example.com",
                "phone": "+919700011133",
                "consent_given": True,
                "consent_text_version": "c",
                "privacy_policy_version": "p",
                "consent_given_at": timezone.now(),
                "consent_ip_hash": "x",
            },
            course=demo_setup["course"],
            branch=None,
            preferred_date=_future_date(),
            preferred_time_band=DemoBooking.TimeBand.AFTERNOON,
        )
        # Re-notify same key via create path is once; simulate second notify
        from apps.communications.demo_bookings import ADMIN_ALERT_KEY
        from apps.communications.services import notify

        notify(
            event_key=ADMIN_ALERT_KEY,
            recipient=demo_setup["admin"],
            student=None,
            variables={"course_title": "x"},
            category=Message.Category.TRANSACTIONAL,
            idempotency_key=f"demo_booking:{booking.pk}:admin_alert",
        )
    assert (
        Message.objects.filter(
            idempotency_key=f"demo_booking:{booking.pk}:admin_alert"
        ).count()
        == 1
    )
