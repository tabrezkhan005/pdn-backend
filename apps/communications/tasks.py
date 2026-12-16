import logging

from celery import shared_task
from django.utils import timezone

from .clients import NotificationClientError, get_email_client, get_whatsapp_client
from .models import Message, MessageEvent, MessageTemplate
from .push import send_push_task  # noqa: F401 — registered with Celery autodiscovery

logger = logging.getLogger(__name__)

@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def send_message_task(self, message_id: int):
    try:
        msg = Message.objects.get(id=message_id)
    except Message.DoesNotExist:
        return

    # Idempotency check before sending
    if msg.status not in (Message.Status.QUEUED, Message.Status.FAILED):
        logger.info(f"Message {message_id} is already in state {msg.status}. Skipping send.")
        return

    # Check Quiet Hours for non-transactional
    if msg.category != Message.Category.TRANSACTIONAL:
        import datetime

        from .services import is_in_quiet_hours
        now = timezone.localtime(timezone.now())
        if is_in_quiet_hours(now):
            # We don't delay it in celery via countdown, we just mark it or requeue it for 07:00.
            # Simplified: just requeue for 7 AM (approx)
            # Assuming tz is IST
            target_time = now.replace(hour=7, minute=0, second=0, microsecond=0)
            if target_time < now:
                target_time += datetime.timedelta(days=1)
            eta = target_time
            # Requeue
            msg.status = Message.Status.QUEUED
            msg.save(update_fields=['status'])
            self.retry(eta=eta)
            return

    msg.status = Message.Status.SENDING
    msg.attempts += 1
    msg.save(update_fields=['status', 'attempts'])

    template = MessageTemplate.objects.filter(key=msg.template_key, channel=msg.channel).first()
    if not template or template.approval_status != MessageTemplate.ApprovalStatus.APPROVED:
        # Existing approval gate — fake mode may still deliver for local/dev.
        from django.conf import settings
        if not settings.USE_FAKE_COMMUNICATIONS:
            msg.status = Message.Status.SUPPRESSED
            if not template:
                msg.error_detail = "Template not found or not APPROVED"
            else:
                # Exact reason string required for Meta DRAFT / unapproved templates (D10).
                msg.error_detail = "template not approved"
            msg.save(update_fields=["status", "error_detail"])
            return

    try:
        # Merge sensitive variables from cache
        from django.core.cache import cache
        sensitive_vars = cache.get(f"sensitive_vars_{msg.id}") or {}
        merged_vars = {**msg.variables, **sensitive_vars}

        if msg.channel == MessageTemplate.Channel.WHATSAPP:
            client = get_whatsapp_client()
            components = []

            # Very basic component building
            if merged_vars:
                params = [{"type": "text", "text": str(v)} for v in merged_vars.values()]
                components.append({"type": "body", "parameters": params})

            resp = client.send_template(
                to=msg.recipient.phone,
                template_name=template.name_on_provider if template and template.name_on_provider else msg.template_key,
                language=template.language if template else "en",
                components=components
            )
            msg.provider_message_id = resp.get("messages", [{}])[0].get("id")

        elif msg.channel == MessageTemplate.Channel.EMAIL:
            client = get_email_client()

            # Very basic text replacement
            html_body = template.body_preview if template else str(merged_vars)
            for k, v in merged_vars.items():
                html_body = html_body.replace(f"{{{{{k}}}}}", str(v))

            resp = client.send_email(
                to=msg.recipient.email,
                subject=f"Notification: {msg.template_key}",
                html_body=html_body
            )
            msg.provider_message_id = resp.get("message_id")

        msg.status = Message.Status.SENT
        msg.sent_at = timezone.now()
        msg.save(update_fields=['status', 'provider_message_id', 'sent_at'])

        MessageEvent.objects.create(message=msg, status=Message.Status.SENT, provider_timestamp=timezone.now())

    except NotificationClientError as e:
        logger.error(f"Failed to send message {message_id}: {e}")
        if e.is_transient:
            # Revert to QUEUED and retry
            msg.status = Message.Status.QUEUED
            msg.save(update_fields=['status'])
            raise self.retry(exc=e, countdown=60 * (2 ** self.request.retries)) from e
        else:
            msg.status = Message.Status.FAILED
            msg.error_code = str(e.provider_error_code) if e.provider_error_code else ""
            msg.error_detail = str(e)
            msg.save(update_fields=['status', 'error_code', 'error_detail'])
            MessageEvent.objects.create(message=msg, status=Message.Status.FAILED, provider_timestamp=timezone.now())

            # Fallback handling for transactional whatsapp messages
            if msg.category == Message.Category.TRANSACTIONAL and msg.channel == MessageTemplate.Channel.WHATSAPP:
                from .services import notify
                # Try email fallback
                fallback_msg = notify(
                    event_key=msg.template_key,
                    recipient=msg.recipient,
                    student=msg.student,
                    variables=msg.variables,
                    category=msg.category,
                    idempotency_key=f"{msg.idempotency_key}_fallback"
                )
                if fallback_msg:
                    fallback_msg.fallback_of = msg
                    fallback_msg.channel = MessageTemplate.Channel.EMAIL
                    fallback_msg.save(update_fields=['fallback_of', 'channel'])

    except Exception as e:
        logger.exception(f"Unexpected error in send_message_task for {message_id}")
        msg.status = Message.Status.FAILED
        msg.error_detail = str(e)
        msg.save(update_fields=['status', 'error_detail'])
        MessageEvent.objects.create(message=msg, status=Message.Status.FAILED, provider_timestamp=timezone.now())

@shared_task(bind=True, max_retries=3)
def execute_broadcast_fanout_task(self, broadcast_id):
    """
    Celery task to fan out a broadcast to its audience.
    """
    from apps.communications.services_broadcast import execute_broadcast_fanout
    execute_broadcast_fanout(broadcast_id)


@shared_task(name="apps.communications.tasks.purge_enquiries_retention_task")
def purge_enquiries_retention_task(*, dry_run: bool = True):
    """
    Weekly retention pass. Default dry_run=True so beat never anonymises
    without an explicit ops change to the schedule kwargs.
    """
    from apps.communications.retention import purge_enquiries_and_contacts

    result = purge_enquiries_and_contacts(dry_run=dry_run)
    logger.info("purge_enquiries_retention_task result=%s", result)
    return result
