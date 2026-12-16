import hashlib
import hmac
import json

import pytest
from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import GuardianProfile, User
from apps.communications.models import (
    InboundMessage,
    Message,
    MessageEvent,
    MessageTemplate,
    RawWebhookPayload,
    SuppressionEntry,
)


@pytest.fixture
def recipient_setup(db):
    from apps.communications.models import NotificationPreference
    user = User.objects.create_user(username="webhookuser", phone="+919876543211", email="webhook@example.com", password="pwd")
    guardian = GuardianProfile.objects.create(user=user)
    NotificationPreference.objects.create(guardian=guardian)
    return user, guardian

@pytest.fixture
def whatsapp_msg(recipient_setup):
    user, _ = recipient_setup
    return Message.objects.create(
        recipient=user,
        channel=MessageTemplate.Channel.WHATSAPP,
        template_key="test_template",
        category=Message.Category.TRANSACTIONAL,
        idempotency_key="webhook_idem_1",
        status=Message.Status.SENT,
        provider_message_id="wa_123"
    )

@pytest.mark.django_db
def test_whatsapp_webhook_handshake(client):
    settings.WHATSAPP_VERIFY_TOKEN = "secret_token"
    url = reverse("whatsapp-webhook")
    response = client.get(url, {"hub.mode": "subscribe", "hub.verify_token": "secret_token", "hub.challenge": "12345"})
    assert response.status_code == 200
    assert response.content.decode() == "12345"

@pytest.mark.django_db
def test_whatsapp_webhook_invalid_signature(client, settings):
    settings.WHATSAPP_APP_SECRET = "test_secret"
    url = reverse("whatsapp-webhook")
    response = client.post(url, data={"entry": []}, content_type="application/json")
    assert response.status_code == 403

@pytest.mark.django_db
def test_whatsapp_webhook_valid_signature_status_update(client, whatsapp_msg):
    settings.WHATSAPP_APP_SECRET = "test_secret"
    payload = {
        "entry": [{
            "changes": [{
                "value": {
                    "statuses": [{
                        "id": "wa_123",
                        "status": "delivered",
                        "timestamp": str(int(timezone.now().timestamp()))
                    }]
                }
            }]
        }]
    }
    payload_bytes = json.dumps(payload).encode('utf-8')
    signature = "sha256=" + hmac.new(b"test_secret", payload_bytes, hashlib.sha256).hexdigest()

    url = reverse("whatsapp-webhook")
    response = client.post(url, data=payload_bytes, content_type="application/json", HTTP_X_HUB_SIGNATURE_256=signature)

    assert response.status_code == 200
    whatsapp_msg.refresh_from_db()
    assert whatsapp_msg.status == Message.Status.DELIVERED
    assert whatsapp_msg.delivered_at is not None
    assert RawWebhookPayload.objects.count() == 1

@pytest.mark.django_db
def test_whatsapp_webhook_out_of_order_status(client, whatsapp_msg):
    # Set status to read
    whatsapp_msg.status = Message.Status.READ
    whatsapp_msg.save()

    settings.WHATSAPP_APP_SECRET = "test_secret"
    payload = {
        "entry": [{
            "changes": [{
                "value": {
                    "statuses": [{
                        "id": "wa_123",
                        "status": "delivered", # older status
                        "timestamp": str(int(timezone.now().timestamp()))
                    }]
                }
            }]
        }]
    }
    payload_bytes = json.dumps(payload).encode('utf-8')
    signature = "sha256=" + hmac.new(b"test_secret", payload_bytes, hashlib.sha256).hexdigest()

    url = reverse("whatsapp-webhook")
    response = client.post(url, data=payload_bytes, content_type="application/json", HTTP_X_HUB_SIGNATURE_256=signature)

    assert response.status_code == 200
    whatsapp_msg.refresh_from_db()
    # Should stay READ, not downgrade to DELIVERED
    assert whatsapp_msg.status == Message.Status.READ
    # But event should be logged
    assert MessageEvent.objects.filter(message=whatsapp_msg, status=Message.Status.DELIVERED).exists()

@pytest.mark.django_db
def test_whatsapp_webhook_inbound_stop(client, recipient_setup):
    user, guardian = recipient_setup

    settings.WHATSAPP_APP_SECRET = "test_secret"
    payload = {
        "entry": [{
            "changes": [{
                "value": {
                    "contacts": [{"wa_id": "+919876543211"}],
                    "messages": [{
                        "id": "inb_1",
                        "text": {"body": "STOP"}
                    }]
                }
            }]
        }]
    }
    payload_bytes = json.dumps(payload).encode('utf-8')
    signature = "sha256=" + hmac.new(b"test_secret", payload_bytes, hashlib.sha256).hexdigest()

    url = reverse("whatsapp-webhook")
    response = client.post(url, data=payload_bytes, content_type="application/json", HTTP_X_HUB_SIGNATURE_256=signature)

    assert response.status_code == 200

    inb = InboundMessage.objects.get(provider_message_id="inb_1")
    assert inb.is_handled
    assert inb.body == "STOP"

    # Should have updated preferences
    guardian.notification_preferences.refresh_from_db()
    assert not guardian.notification_preferences.whatsapp_marketing

    # Should have added suppression
    assert SuppressionEntry.objects.filter(recipient_value="+919876543211", reason=SuppressionEntry.Reason.OPTED_OUT).exists()

@pytest.mark.django_db
def test_anymail_bounce_tracking(recipient_setup):
    user, guardian = recipient_setup
    msg = Message.objects.create(
        recipient=user,
        channel=MessageTemplate.Channel.EMAIL,
        template_key="test_template",
        category=Message.Category.TRANSACTIONAL,
        idempotency_key="email_idem_1",
        status=Message.Status.SENT,
        provider_message_id="email_123"
    )

    # Simulate anymail tracking signal
    from anymail.signals import AnymailTrackingEvent, tracking
    event = AnymailTrackingEvent(
        event_type="bounced",
        message_id="email_123",
        recipient="webhook@example.com",
        reject_reason="hard bounce"
    )
    tracking.send(sender=None, event=event, esp_name="SES")

    msg.refresh_from_db()
    assert msg.status == Message.Status.FAILED
    assert msg.error_detail == "hard bounce"

    assert SuppressionEntry.objects.filter(recipient_value="webhook@example.com", reason=SuppressionEntry.Reason.BOUNCED).exists()
