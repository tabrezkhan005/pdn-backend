import hashlib
import hmac
import json
import logging

from django.conf import settings
from django.http import HttpResponse, HttpResponseForbidden
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from .models import (
    InboundMessage,
    Message,
    MessageEvent,
    MessageTemplate,
    RawWebhookPayload,
    SuppressionEntry,
)

logger = logging.getLogger(__name__)

def verify_whatsapp_signature(payload_body: bytes, signature_header: str) -> bool:
    """Verifies the X-Hub-Signature-256 header from WhatsApp."""
    if not signature_header or not signature_header.startswith("sha256="):
        return False

    secret = (settings.WHATSAPP_APP_SECRET or "").encode("utf-8")
    if not secret:
        return False

    expected_signature = hmac.new(secret, payload_body, hashlib.sha256).hexdigest()
    received_signature = signature_header.split("sha256=")[1]

    return hmac.compare_digest(expected_signature, received_signature)

def handle_whatsapp_status(status_obj: dict):
    """Handles an individual status update from WhatsApp."""
    wa_message_id = status_obj.get("id")
    status_text = status_obj.get("status") # sent, delivered, read, failed
    timestamp_str = status_obj.get("timestamp")

    if not wa_message_id or not status_text:
        return

    # Find message
    msg = Message.objects.filter(provider_message_id=wa_message_id, channel=MessageTemplate.Channel.WHATSAPP).first()
    if not msg:
        logger.warning(f"Status update for unknown WhatsApp message {wa_message_id}")
        return

    # Convert status
    status_map = {
        "sent": Message.Status.SENT,
        "delivered": Message.Status.DELIVERED,
        "read": Message.Status.READ,
        "failed": Message.Status.FAILED
    }

    new_status = status_map.get(status_text)
    if not new_status:
        return

    provider_timestamp = None
    if timestamp_str:
        try:
            import datetime
            provider_timestamp = datetime.datetime.fromtimestamp(int(timestamp_str), tz=datetime.UTC)
        except (ValueError, TypeError):
            pass

    # Status hierarchy to prevent out-of-order downgrade
    hierarchy = {
        Message.Status.QUEUED: 0,
        Message.Status.SENDING: 1,
        Message.Status.SENT: 2,
        Message.Status.DELIVERED: 3,
        Message.Status.READ: 4,
        Message.Status.FAILED: 5, # Failed is terminal
        Message.Status.SUPPRESSED: 5,
        Message.Status.EXPIRED: 5
    }

    current_rank = hierarchy.get(msg.status, 0)
    new_rank = hierarchy.get(new_status, 0)

    # Always record the event
    MessageEvent.objects.create(
        message=msg,
        status=new_status,
        provider_timestamp=provider_timestamp,
        raw_payload=status_obj
    )

    if new_rank >= current_rank:
        msg.status = new_status
        if new_status == Message.Status.DELIVERED and not msg.delivered_at:
            msg.delivered_at = provider_timestamp or timezone.now()
        elif new_status == Message.Status.READ and not msg.read_at:
            msg.read_at = provider_timestamp or timezone.now()

        if new_status == Message.Status.FAILED:
            errors = status_obj.get("errors", [])
            if errors:
                msg.error_code = str(errors[0].get("code", ""))
                msg.error_detail = errors[0].get("title", "")

        msg.save(update_fields=['status', 'delivered_at', 'read_at', 'error_code', 'error_detail'])

def handle_whatsapp_message(msg_obj: dict, contact_obj: dict):
    """Handles inbound WhatsApp messages."""
    sender = contact_obj.get("wa_id", "")
    message_id = msg_obj.get("id", "")

    if not sender or not message_id:
        return

    # Prevent duplicate handling
    if InboundMessage.objects.filter(provider_message_id=message_id).exists():
        return

    text_obj = msg_obj.get("text", {})
    body = text_obj.get("body", "").strip()

    is_handled = False
    lower_body = body.lower()

    # Opt-out keywords (English, Telugu, Hindi)
    opt_out_keywords = ["stop", "unsubscribe", "cancel", "ఆపు", "అన్‌సబ్‌స్క్రైబ్", "बंद करें"]
    opt_in_keywords = ["start", "subscribe", "ప్రారంభించండి", "సబ్‌స్క్రైబ్", "शुरू करें"]

    if any(lower_body == kw for kw in opt_out_keywords):
        # Opt-out
        from apps.accounts.models import User
        user = User.objects.filter(phone=sender).first()
        if user and hasattr(user, 'guardian_profile'):
            pref = user.guardian_profile.notification_preferences
            pref.whatsapp_marketing = False
            pref.whatsapp_announcements = False
            pref.save()

            # Record suppression
            SuppressionEntry.objects.update_or_create(
                recipient_value=sender,
                channel=MessageTemplate.Channel.WHATSAPP,
                defaults={"reason": SuppressionEntry.Reason.OPTED_OUT, "notes": "Via inbound keyword"}
            )

            # Revoke consent
            from apps.accounts.services import record_consent
            record_consent(user.guardian_profile, consent_type="marketing", granted=False, source="whatsapp_inbound")

        is_handled = True

    elif any(lower_body == kw for kw in opt_in_keywords):
        # Opt-in
        from apps.accounts.models import User
        user = User.objects.filter(phone=sender).first()
        if user and hasattr(user, 'guardian_profile'):
            pref = user.guardian_profile.notification_preferences
            pref.whatsapp_marketing = True
            pref.whatsapp_announcements = True
            pref.save()

            SuppressionEntry.objects.filter(
                recipient_value=sender,
                channel=MessageTemplate.Channel.WHATSAPP,
                reason=SuppressionEntry.Reason.OPTED_OUT
            ).delete()

            from apps.accounts.services import record_consent
            record_consent(user.guardian_profile, consent_type="marketing", granted=True, source="whatsapp_inbound")

        is_handled = True

    InboundMessage.objects.create(
        provider="whatsapp",
        sender=sender,
        body=body,
        provider_message_id=message_id,
        is_handled=is_handled
    )


@csrf_exempt
def whatsapp_webhook(request):
    """WhatsApp Cloud API Webhook."""
    if request.method == "GET":
        mode = request.GET.get("hub.mode")
        token = request.GET.get("hub.verify_token")
        challenge = request.GET.get("hub.challenge")

        expected_token = settings.WHATSAPP_VERIFY_TOKEN
        if not expected_token:
            return HttpResponse("WhatsApp verify token not configured", status=503)
        if mode == "subscribe" and token == expected_token:
            return HttpResponse(challenge, status=200)
        return HttpResponseForbidden("Invalid verify token")

    if request.method == "POST":
        if not settings.WHATSAPP_APP_SECRET:
            return HttpResponse("WhatsApp app secret not configured", status=503)
        signature = request.headers.get("X-Hub-Signature-256")
        if not verify_whatsapp_signature(request.body, signature):
            logger.error("WhatsApp Webhook Signature Verification Failed")
            return HttpResponseForbidden("Invalid signature")

        try:
            data = json.loads(request.body)
        except json.JSONDecodeError:
            return HttpResponse(status=400)

        # Store raw payload for audit (admin only)
        # Convert headers to a serializable dict safely
        headers_dict = dict(request.headers.items())
        RawWebhookPayload.objects.create(
            provider="whatsapp",
            payload=data,
            headers=headers_dict
        )

        entries = data.get("entry", [])
        for entry in entries:
            for change in entry.get("changes", []):
                value = change.get("value", {})

                # Handle Statuses
                for status in value.get("statuses", []):
                    handle_whatsapp_status(status)

                # Handle Messages
                contacts = value.get("contacts", [])
                messages = value.get("messages", [])

                if contacts and messages:
                    contact_obj = contacts[0]
                    for msg_obj in messages:
                        handle_whatsapp_message(msg_obj, contact_obj)

        return HttpResponse("EVENT_RECEIVED", status=200)

    return HttpResponse(status=405)
