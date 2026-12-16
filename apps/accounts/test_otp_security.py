"""STAGE 1: OTP must never persist in Message rows or idempotency keys."""

from unittest.mock import patch

import pytest
from django.core.cache import cache

from apps.accounts.models import User
from apps.accounts.otp import ConsoleOTPDelivery, OTPService, WhatsAppOTPDelivery
from apps.communications.models import Message, MessageEvent, MessageTemplate


@pytest.mark.django_db
def test_otp_not_stored_in_message_or_idempotency_key(settings):
    settings.DEBUG = False  # force WhatsApp path
    user = User.objects.create_user(
        username="otp_user",
        role=User.Role.GUARDIAN,
        phone="+919999990001",
    )
    MessageTemplate.objects.create(
        key="otp_delivery",
        channel=MessageTemplate.Channel.WHATSAPP,
        category=MessageTemplate.Category.AUTHENTICATION,
        approval_status=MessageTemplate.ApprovalStatus.APPROVED,
    )

    otp_code = "654321"
    with patch("apps.communications.services.send_message_task.delay"):
        WhatsAppOTPDelivery().send_otp(user.phone, otp_code)

    for msg in Message.objects.all():
        blob = f"{msg.idempotency_key}|{msg.variables}|{msg.provider_message_id}|{msg.error_detail}"
        assert otp_code not in blob
        assert "otp_" in msg.idempotency_key
        assert otp_code not in msg.idempotency_key
        # time-bucket key: otp_<user_id>_<purpose>_<bucket>
        assert str(user.id) in msg.idempotency_key
        assert "_login_" in msg.idempotency_key

    for ev in MessageEvent.objects.all():
        assert otp_code not in str(ev.__dict__)


@pytest.mark.django_db
def test_otp_service_flow_leaves_no_code_in_messages(settings):
    settings.DEBUG = False
    user = User.objects.create_user(
        username="otp_user2",
        role=User.Role.GUARDIAN,
        phone="+919999990002",
    )
    MessageTemplate.objects.create(
        key="otp_delivery",
        channel=MessageTemplate.Channel.WHATSAPP,
        category=MessageTemplate.Category.AUTHENTICATION,
        approval_status=MessageTemplate.ApprovalStatus.APPROVED,
    )

    captured = {}

    class CaptureDelivery:
        def send_otp(self, phone, otp):
            captured["otp"] = otp
            WhatsAppOTPDelivery().send_otp(phone, otp)

    with patch("apps.accounts.otp.get_otp_delivery", return_value=CaptureDelivery()):
        with patch("apps.communications.services.send_message_task.delay"):
            OTPService.generate_and_send(user.phone)

    assert "otp" in captured
    code = captured["otp"]
    for msg in Message.objects.filter(recipient=user):
        assert code not in msg.idempotency_key
        assert code not in str(msg.variables)


@pytest.mark.django_db
def test_console_otp_never_logs_when_not_debug(settings, caplog):
    settings.DEBUG = False
    with caplog.at_level("INFO"):
        ConsoleOTPDelivery().send_otp("+919999990099", "111222")
    assert "111222" not in caplog.text


@pytest.mark.django_db
def test_console_otp_logs_only_when_debug(settings, caplog):
    settings.DEBUG = True
    with caplog.at_level("INFO"):
        ConsoleOTPDelivery().send_otp("+919999990098", "333444")
    assert "333444" in caplog.text
    cache.clear()
