import logging

from django.db import transaction

from apps.accounts.models import StudentProfile
from apps.communications.models import Broadcast, Message, MessageTemplate
from apps.communications.services import notify

logger = logging.getLogger(__name__)

def resolve_audience(audience_filter: dict):
    """
    Resolves a JSON filter into a queryset of StudentProfile objects.
    Valid types: 'all_active_students', 'unpaid_dues'
    """
    filter_type = audience_filter.get("type", "all_active_students")

    if filter_type == "all_active_students":
        from apps.academics.models import Enrollment
        # Get all students with an active enrollment
        active_student_ids = Enrollment.objects.filter(status=Enrollment.Status.ACTIVE).values_list("student_id", flat=True)
        return StudentProfile.objects.filter(id__in=active_student_ids).distinct()

    elif filter_type == "unpaid_dues":
        from apps.fees.models import Invoice
        # Get all students with overdue or partially paid invoices
        unpaid_student_ids = Invoice.objects.filter(status__in=[Invoice.Status.OVERDUE, Invoice.Status.PARTIALLY_PAID, Invoice.Status.ISSUED]).values_list("student_id", flat=True)
        return StudentProfile.objects.filter(id__in=unpaid_student_ids).distinct()

    # Default fallback: none
    return StudentProfile.objects.none()

def preview_broadcast(broadcast_id):
    """
    Calculates recipient counts and cost for a broadcast.
    Moves status to PREVIEWED.
    """
    with transaction.atomic():
        broadcast = Broadcast.objects.select_for_update().get(id=broadcast_id)
        if broadcast.status != Broadcast.Status.DRAFT and broadcast.status != Broadcast.Status.PREVIEWING:
            return broadcast

        broadcast.status = Broadcast.Status.PREVIEWING
        broadcast.save(update_fields=['status'])

        students = resolve_audience(broadcast.audience_filter)
        count = students.count()

        broadcast.preview_count = count

        # Estimate cost (e.g., 50 paise per WhatsApp, 10 paise per Email)
        if broadcast.template.channel == MessageTemplate.Channel.WHATSAPP:
            cost_per_msg = 50
        else:
            cost_per_msg = 10

        broadcast.preview_cost_paise = count * cost_per_msg

        broadcast.status = Broadcast.Status.PREVIEWED
        broadcast.save(update_fields=['status', 'preview_count', 'preview_cost_paise'])

    return broadcast

def confirm_broadcast(broadcast_id):
    """
    Approves the broadcast and begins queueing messages.
    Moves status to SENDING.
    """
    with transaction.atomic():
        broadcast = Broadcast.objects.select_for_update().get(id=broadcast_id)
        if broadcast.status != Broadcast.Status.PREVIEWED:
            raise ValueError("Broadcast must be previewed before sending.")

        broadcast.status = Broadcast.Status.SENDING
        broadcast.save(update_fields=['status'])

        # Ideally, offload the fan-out to a celery task if the audience is large.
        # For simplicity, we queue the fan-out task immediately.
        from apps.communications.tasks import execute_broadcast_fanout_task
        transaction.on_commit(lambda: execute_broadcast_fanout_task.delay(broadcast.id))

    return broadcast

def execute_broadcast_fanout(broadcast_id):
    """
    Generates messages for all recipients in the audience.
    """
    broadcast = Broadcast.objects.get(id=broadcast_id)
    if broadcast.status == Broadcast.Status.CANCELLED:
        return

    students = resolve_audience(broadcast.audience_filter)

    sent_count = 0
    failed_count = 0

    for student in students:
        # Check if cancelled mid-flight
        broadcast.refresh_from_db(fields=['status'])
        if broadcast.status == Broadcast.Status.CANCELLED:
            break

        guardian = getattr(student, 'guardian', None)
        if not guardian or not guardian.user:
            failed_count += 1
            continue

        # Map template category to message category
        msg_category = Message.Category.MARKETING if broadcast.template.category == MessageTemplate.Category.MARKETING else Message.Category.ANNOUNCEMENTS

        try:
            # We use notify() to respect suppression, quiet hours, and preferences.
            msg = notify(
                event_key=broadcast.template.key,
                recipient=guardian.user,
                student=student,
                variables={},
                category=msg_category,
                idempotency_key=f"bc_{broadcast.id}_stu_{student.id}",
            )
            if msg is None:
                failed_count += 1
                continue
            msg.broadcast = broadcast
            msg.save(update_fields=["broadcast"])
            sent_count += 1
        except Exception as e:
            logger.error(f"Broadcast {broadcast.id} failed to notify student {student.id}: {e}")
            failed_count += 1

    broadcast.sent_count = sent_count
    broadcast.failed_count = failed_count
    if broadcast.status != Broadcast.Status.CANCELLED:
        broadcast.status = Broadcast.Status.COMPLETED
    broadcast.save(update_fields=['status', 'sent_count', 'failed_count'])

def cancel_broadcast(broadcast_id):
    """
    Cancels a broadcast. Any queued messages that haven't been sent should ideally be aborted.
    For simplicity, we mark the broadcast as CANCELLED so the fanout stops.
    """
    with transaction.atomic():
        broadcast = Broadcast.objects.select_for_update().get(id=broadcast_id)
        if broadcast.status in [Broadcast.Status.COMPLETED, Broadcast.Status.CANCELLED]:
            return broadcast

        broadcast.status = Broadcast.Status.CANCELLED
        broadcast.save(update_fields=['status'])

        # Attempt to mark already generated but unsent messages as SUPPRESSED
        Message.objects.filter(
            broadcast=broadcast,
            status=Message.Status.QUEUED
        ).update(status=Message.Status.SUPPRESSED)

    return broadcast
