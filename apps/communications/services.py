import logging
from datetime import datetime, time

from django.db import transaction

from .models import Message, MessageTemplate, NotificationPreference, SuppressionEntry
from .push import copy_for_event, record_and_push
from .tasks import send_message_task

logger = logging.getLogger(__name__)

QUIET_HOURS_START = time(21, 0)
QUIET_HOURS_END = time(7, 0)

def is_in_quiet_hours(dt: datetime) -> bool:
    """Checks if a given datetime is within quiet hours (default 21:00 to 07:00 IST)."""
    current_time = dt.time()
    if QUIET_HOURS_START > QUIET_HOURS_END:
        return current_time >= QUIET_HOURS_START or current_time < QUIET_HOURS_END
    else:
        return QUIET_HOURS_START <= current_time < QUIET_HOURS_END

def _template_is_sendable(template: MessageTemplate | None) -> bool:
    """Approved templates always sendable; DRAFT/etc. only under USE_FAKE_COMMUNICATIONS."""
    if not template:
        return False
    from django.conf import settings

    if template.approval_status == MessageTemplate.ApprovalStatus.APPROVED:
        return True
    return bool(settings.USE_FAKE_COMMUNICATIONS)


def notify(event_key: str, recipient, student, variables: dict, category: str, idempotency_key: str, sensitive_variables: dict = None):
    """
    Single entry point for all outbound communications.
    """
    # 1. Check idempotency
    existing = Message.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        logger.info(f"Message {idempotency_key} already exists. Skipping.")
        return existing

    # App inbox + push is independent of WhatsApp/email template approval.
    # Channel fallbacks re-enter notify() for the same event; the inbox already has it.
    if not idempotency_key.endswith("_fallback"):
        title, body = copy_for_event(event_key, student, variables or {})
        record_and_push(recipient, event_key, title, body, student=student)

    # 2. Get active templates for event_key
    templates = MessageTemplate.objects.filter(key=event_key, is_active=True)
    if not templates.exists():
        logger.warning(f"No active templates found for {event_key}")
        return None

    wa_template = templates.filter(channel=MessageTemplate.Channel.WHATSAPP).first()
    email_template = templates.filter(channel=MessageTemplate.Channel.EMAIL).first()

    # If WhatsApp exists but is not approved (and not fake), record suppression then
    # fall through to email so guardians still get confirmation (D10).
    wa_unapproved = None
    if wa_template and not _template_is_sendable(wa_template):
        wa_unapproved = wa_template
        wa_template = None

    # 3. Check Preferences
    pref, _ = NotificationPreference.objects.get_or_create(
        guardian=getattr(recipient, 'guardian_profile', None)
    ) if hasattr(recipient, 'guardian_profile') else (None, None)

    channel_to_use = None
    template_to_use = None

    if pref:
        if category == Message.Category.TRANSACTIONAL:
            if pref.whatsapp_transactional and wa_template:
                channel_to_use = MessageTemplate.Channel.WHATSAPP
                template_to_use = wa_template
            elif email_template:
                channel_to_use = MessageTemplate.Channel.EMAIL
                template_to_use = email_template
        elif category == Message.Category.REMINDERS:
            if pref.whatsapp_reminders and wa_template:
                channel_to_use = MessageTemplate.Channel.WHATSAPP
                template_to_use = wa_template
            elif pref.email_reminders and email_template:
                channel_to_use = MessageTemplate.Channel.EMAIL
                template_to_use = email_template
        elif category == Message.Category.ANNOUNCEMENTS:
            if pref.whatsapp_announcements and wa_template:
                channel_to_use = MessageTemplate.Channel.WHATSAPP
                template_to_use = wa_template
            elif pref.email_announcements and email_template:
                channel_to_use = MessageTemplate.Channel.EMAIL
                template_to_use = email_template
        elif category == Message.Category.MARKETING:
            if pref.whatsapp_marketing and wa_template:
                channel_to_use = MessageTemplate.Channel.WHATSAPP
                template_to_use = wa_template
            elif pref.email_marketing and email_template:
                channel_to_use = MessageTemplate.Channel.EMAIL
                template_to_use = email_template
    else:
        # Default to email if no guardian profile (e.g. staff)
        if email_template:
            channel_to_use = MessageTemplate.Channel.EMAIL
            template_to_use = email_template
        elif wa_template:
            channel_to_use = MessageTemplate.Channel.WHATSAPP
            template_to_use = wa_template

    # 4. Suppression Rules
    recipient_val = recipient.phone if channel_to_use == MessageTemplate.Channel.WHATSAPP else recipient.email
    is_suppressed = False

    if SuppressionEntry.objects.filter(recipient_value=recipient_val, channel=channel_to_use).exists():
        is_suppressed = True

    if wa_unapproved and not Message.objects.filter(
        idempotency_key=f"{idempotency_key}:wa_not_approved"
    ).exists():
        Message.objects.create(
            recipient=recipient,
            student=student,
            channel=MessageTemplate.Channel.WHATSAPP,
            template_key=event_key,
            category=category,
            variables=variables,
            idempotency_key=f"{idempotency_key}:wa_not_approved",
            status=Message.Status.SUPPRESSED,
            error_detail="template not approved",
        )

    if not channel_to_use or not template_to_use:
        # Create a suppressed message if no channel found
        msg = Message.objects.create(
            recipient=recipient,
            student=student,
            channel=MessageTemplate.Channel.EMAIL, # fallback enum
            template_key=event_key,
            category=category,
            variables=variables,
            idempotency_key=idempotency_key,
            status=Message.Status.SUPPRESSED,
            error_detail="No allowed channel or template found."
        )
        return msg

    # 5. Create Message
    msg = Message.objects.create(
        recipient=recipient,
        student=student,
        channel=channel_to_use,
        template_key=template_to_use.key,
        category=category,
        variables=variables,
        idempotency_key=idempotency_key,
        status=Message.Status.SUPPRESSED if is_suppressed else Message.Status.QUEUED
    )

    if sensitive_variables:
        from django.core.cache import cache
        cache.set(f"sensitive_vars_{msg.id}", sensitive_variables, timeout=300) # 5 mins

    if not is_suppressed:
        # 6. Queue Task
        transaction.on_commit(lambda: send_message_task.delay(msg.id))

    return msg

def generate_join_token(session_id: str, student_id: str) -> str:
    """
    Generates a secure, signed token for joining a class session.
    """
    from django.core.signing import Signer
    signer = Signer(salt="class_join_link")
    payload = f"{session_id}:{student_id}"
    return signer.sign(payload)
