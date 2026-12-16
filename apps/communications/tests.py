from unittest.mock import patch

import pytest

from apps.accounts.models import GuardianProfile, User
from apps.communications.clients import NotificationClientError
from apps.communications.models import (
    Message,
    MessageTemplate,
    SuppressionEntry,
)
from apps.communications.services import notify


@pytest.fixture
def recipient_setup(db):
    user = User.objects.create_user(username="testuser", phone="+919876543210", email="test@example.com", password="pwd", role=User.Role.GUARDIAN)
    guardian = GuardianProfile.objects.create(user=user)
    return user, guardian

@pytest.fixture
def templates_setup(db):
    wa_tmpl = MessageTemplate.objects.create(
        key="test_event", channel=MessageTemplate.Channel.WHATSAPP,
        category=MessageTemplate.Category.UTILITY, approval_status=MessageTemplate.ApprovalStatus.APPROVED
    )
    email_tmpl = MessageTemplate.objects.create(
        key="test_event", channel=MessageTemplate.Channel.EMAIL,
        category=MessageTemplate.Category.UTILITY, approval_status=MessageTemplate.ApprovalStatus.APPROVED
    )
    return wa_tmpl, email_tmpl

@pytest.mark.django_db
def test_idempotency(recipient_setup, templates_setup):
    user, guardian = recipient_setup

    # Send first time
    msg1 = notify("test_event", user, None, {"var": "1"}, Message.Category.TRANSACTIONAL, "idem_123")
    assert msg1.status == Message.Status.QUEUED

    # Send second time with same idempotency_key
    msg2 = notify("test_event", user, None, {"var": "2"}, Message.Category.TRANSACTIONAL, "idem_123")
    assert msg1.id == msg2.id # should return the exact same object, not a new one
    assert Message.objects.count() == 1

@pytest.mark.django_db
def test_suppression_rules(recipient_setup, templates_setup):
    user, guardian = recipient_setup

    # Add suppression entry
    SuppressionEntry.objects.create(
        recipient_value=user.phone,
        channel=MessageTemplate.Channel.WHATSAPP,
        reason=SuppressionEntry.Reason.OPTED_OUT
    )

    msg = notify("test_event", user, None, {}, Message.Category.TRANSACTIONAL, "suppressed_123")
    assert msg.status == Message.Status.SUPPRESSED

@pytest.mark.django_db
def test_email_fallback_on_permanent_failure(recipient_setup, templates_setup):
    user, guardian = recipient_setup

    msg = notify("test_event", user, None, {}, Message.Category.TRANSACTIONAL, "fallback_123")

    with patch("apps.communications.tasks.get_whatsapp_client") as mock_get_client:
        mock_client = mock_get_client.return_value
        # Raise permanent error
        mock_client.send_template.side_effect = NotificationClientError("Bad number", is_transient=False, provider_error_code=100)

        from apps.communications.tasks import send_message_task
        send_message_task(msg.id)

    msg.refresh_from_db()
    assert msg.status == Message.Status.FAILED
    assert msg.error_code == "100"

    # Fallback should have been created
    fallback = Message.objects.get(fallback_of=msg)
    assert fallback.channel == MessageTemplate.Channel.EMAIL
    assert fallback.status == Message.Status.QUEUED

@pytest.mark.django_db
def test_quiet_hours_delay(recipient_setup, templates_setup):
    user, guardian = recipient_setup

    # ANNOUNCEMENTS category is subject to quiet hours and defaults to True in preferences
    msg = notify("test_event", user, None, {}, Message.Category.ANNOUNCEMENTS, "quiet_123")

    with patch("apps.communications.services.is_in_quiet_hours") as mock_quiet:
        mock_quiet.return_value = True

        with patch("apps.communications.tasks.send_message_task.retry") as mock_retry:
            from apps.communications.tasks import send_message_task
            send_message_task(msg.id)

            # Should have called retry to delay to 7 AM
            mock_retry.assert_called_once()

@pytest.mark.django_db
def test_otp_redaction(recipient_setup):
    user, guardian = recipient_setup

    MessageTemplate.objects.create(
        key="otp_delivery",
        channel=MessageTemplate.Channel.WHATSAPP,
        category=MessageTemplate.Category.AUTHENTICATION,
        approval_status=MessageTemplate.ApprovalStatus.APPROVED,
    )

    from apps.accounts.otp import WhatsAppOTPDelivery

    delivery = WhatsAppOTPDelivery()

    with patch("apps.communications.services.send_message_task.delay"):
        delivery.send_otp(user.phone, "123456")

    msg = Message.objects.get(template_key="otp_delivery")
    assert "123456" not in str(msg.variables)
    assert msg.variables == {}
    assert "123456" not in msg.idempotency_key
    assert f"otp_{user.id}_login_" in msg.idempotency_key

    from django.core.cache import cache
    sensitive = cache.get(f"sensitive_vars_{msg.id}")
    assert sensitive == {"1": "123456"}

@pytest.mark.django_db
def test_tracked_join_link(client, recipient_setup):
    user, guardian = recipient_setup
    client.force_login(user)

    from datetime import timedelta

    from django.urls import reverse
    from django.utils import timezone

    from apps.academics.models import Batch, ClassSession, Course
    from apps.accounts.models import Branch, StaffProfile, StudentProfile
    from apps.communications.services import generate_join_token

    branch = Branch.objects.create(name="Test Branch")
    student = StudentProfile.objects.create(guardian=guardian, full_name="Link Test", date_of_birth="2010-01-01", branch=branch)
    course = Course.objects.create(title="Test Course", slug="tc")
    from apps.academics.models import Level
    level = Level.objects.create(course=course, name="Test Level")
    teacher = StaffProfile.objects.create(user=user)
    batch = Batch.objects.create(course=course, level=level, branch=branch, teacher=teacher, name="Test Batch", days_of_week=[], start_time="10:00:00", end_time="11:00:00", capacity=10)
    from apps.academics.models import Enrollment
    Enrollment.objects.create(student=student, batch=batch, status=Enrollment.Status.ACTIVE)

    session = ClassSession.objects.create(
        batch=batch,
        starts_at=timezone.now(),
        ends_at=timezone.now() + timedelta(hours=1),
        meeting_url="https://zoom.us/j/123"
    )

    token = generate_join_token(str(session.id), str(student.id))

    url = reverse("tracked-join-link")
    response = client.post(url, data={"token": token}, content_type="application/json")

    assert response.status_code == 200
    assert response.json()["meeting_url"] == "https://zoom.us/j/123"

    from apps.attendance.models import Attendance, SessionJoin
    assert SessionJoin.objects.filter(session=session, student=student).exists()
    assert Attendance.objects.filter(session=session, student=student, status=Attendance.Status.PRESENT).exists()

@pytest.mark.django_db(transaction=True)
def test_broadcast_lifecycle(recipient_setup, templates_setup):
    from apps.communications.models import SuppressionEntry
    SuppressionEntry.objects.all().delete()

    user, guardian = recipient_setup
    wa_tmpl, email_tmpl = templates_setup

    from apps.accounts.models import Branch, StaffProfile, StudentProfile
    branch = Branch.objects.create(name="Test Branch")
    student = StudentProfile.objects.create(guardian=guardian, full_name="Broadcast Test", date_of_birth="2010-01-01", branch=branch)

    from apps.academics.models import Batch, Course, Enrollment, Level
    course = Course.objects.create(title="Test Course", slug="tb-tc")
    level = Level.objects.create(course=course, name="Test Level")
    teacher = StaffProfile.objects.create(user=user)
    batch = Batch.objects.create(course=course, level=level, branch=branch, teacher=teacher, name="Test Batch", days_of_week=[], start_time="10:00:00", end_time="11:00:00", capacity=10)
    Enrollment.objects.create(student=student, batch=batch, status=Enrollment.Status.ACTIVE)

    from apps.communications.models import Broadcast
    broadcast = Broadcast.objects.create(
        name="Test Broadcast",
        template=wa_tmpl,
        audience_filter={"type": "all_active_students"}
    )

    from apps.communications.services_broadcast import (
        cancel_broadcast,
        confirm_broadcast,
        preview_broadcast,
    )

    # 1. Preview
    broadcast = preview_broadcast(broadcast.id)
    assert broadcast.status == Broadcast.Status.PREVIEWED
    assert broadcast.preview_count == 1
    assert broadcast.preview_cost_paise == 50

    # 2. Confirm
    with patch("apps.communications.tasks.execute_broadcast_fanout_task.delay") as mock_delay:
        broadcast = confirm_broadcast(broadcast.id)
        assert broadcast.status == Broadcast.Status.SENDING
        mock_delay.assert_called_once_with(broadcast.id)

    # 3. Fanout
    from apps.communications.services_broadcast import execute_broadcast_fanout
    execute_broadcast_fanout(broadcast.id)

    broadcast.refresh_from_db()
    assert broadcast.status == Broadcast.Status.COMPLETED
    assert broadcast.sent_count == 1

    msg = Message.objects.get(broadcast=broadcast)
    assert msg.recipient == user
    assert msg.status == Message.Status.QUEUED

    # Test Cancel mid-flight
    broadcast2 = Broadcast.objects.create(
        name="Test Broadcast 2",
        template=wa_tmpl,
        audience_filter={"type": "all_active_students"}
    )
    broadcast2 = preview_broadcast(broadcast2.id)
    broadcast2 = confirm_broadcast(broadcast2.id)
    broadcast2 = cancel_broadcast(broadcast2.id)
    assert broadcast2.status == Broadcast.Status.CANCELLED

    execute_broadcast_fanout(broadcast2.id)
    broadcast2.refresh_from_db()
    assert broadcast2.sent_count == 0 # Fanout aborted
