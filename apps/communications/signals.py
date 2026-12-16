import logging

from anymail.signals import tracking
from django.dispatch import receiver
from django.utils import timezone

from .models import Message, MessageEvent, MessageTemplate, SuppressionEntry

logger = logging.getLogger(__name__)

@receiver(tracking)
def handle_email_tracking(sender, event, esp_name, **kwargs):
    """
    Handles tracking events from django-anymail (SES SNS).
    """
    message_id = event.message_id
    if not message_id:
        return

    msg = Message.objects.filter(provider_message_id=message_id, channel=MessageTemplate.Channel.EMAIL).first()
    if not msg:
        logger.warning(f"Email tracking event for unknown message ID: {message_id}")
        return

    # event.event_type can be: 'queued', 'sent', 'rejected', 'failed', 'bounced', 'deferred', 'delivered', 'opened', 'clicked', 'complained', 'unsubscribed'
    status_map = {
        'sent': Message.Status.SENT,
        'delivered': Message.Status.DELIVERED,
        'opened': Message.Status.READ,
        'clicked': Message.Status.READ,
        'bounced': Message.Status.FAILED,
        'rejected': Message.Status.FAILED,
        'failed': Message.Status.FAILED,
        'complained': Message.Status.FAILED
    }

    new_status = status_map.get(event.event_type)
    if not new_status:
        return

    hierarchy = {
        Message.Status.QUEUED: 0,
        Message.Status.SENDING: 1,
        Message.Status.SENT: 2,
        Message.Status.DELIVERED: 3,
        Message.Status.READ: 4,
        Message.Status.FAILED: 5,
        Message.Status.SUPPRESSED: 5,
        Message.Status.EXPIRED: 5
    }

    current_rank = hierarchy.get(msg.status, 0)
    new_rank = hierarchy.get(new_status, 0)

    provider_timestamp = event.timestamp or timezone.now()

    MessageEvent.objects.create(
        message=msg,
        status=new_status,
        provider_timestamp=provider_timestamp,
        raw_payload={"event_type": event.event_type, "description": event.description, "reject_reason": event.reject_reason}
    )

    if new_rank >= current_rank:
        msg.status = new_status
        if new_status == Message.Status.DELIVERED and not msg.delivered_at:
            msg.delivered_at = provider_timestamp
        elif new_status == Message.Status.READ and not msg.read_at:
            msg.read_at = provider_timestamp

        if new_status == Message.Status.FAILED:
            msg.error_detail = event.description or event.reject_reason or event.event_type

        msg.save(update_fields=['status', 'delivered_at', 'read_at', 'error_detail'])

    # Handle Bounce/Complaint Suppressions
    if event.event_type in ('bounced', 'complained'):
        reason = SuppressionEntry.Reason.BOUNCED if event.event_type == 'bounced' else SuppressionEntry.Reason.COMPLAINED
        SuppressionEntry.objects.update_or_create(
            recipient_value=event.recipient,
            channel=MessageTemplate.Channel.EMAIL,
            defaults={"reason": reason, "notes": msg.error_detail}
        )
