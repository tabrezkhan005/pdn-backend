"""
Demo class booking create/confirm + notify()-only alerts (STAGE 4 / D6 / D10).

WhatsApp template `demo_booking_confirmed` stays DRAFT until Meta approval.
Submit this body text to Meta (document in PUBLIC_SITE_BACKEND.md):

  Hello {{parent_name}}, your demo class for {{course_title}} is confirmed
  for {{confirmed_slot}}. Reply STOP to opt out.

TODO(conversion): Marking CONVERTED does not auto-create a StudentProfile.
Admin must complete admission through the existing student/enrolment flow,
then set status=CONVERTED and note the student id in `notes`.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date, timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.academics.models import Branch, Course
from apps.accounts.models import User
from apps.accounts.services import log_audit_event

from .models import AdmissionEnquiry, DemoBooking, Message, MessageTemplate
from .services import notify

logger = logging.getLogger(__name__)

ADMIN_ALERT_KEY = "demo_booking_admin_alert"
CONFIRM_KEY = "demo_booking_confirmed"

WHATSAPP_CONFIRM_META_BODY = (
    "Hello {{parent_name}}, your demo class for {{course_title}} is confirmed "
    "for {{confirmed_slot}}. Reply STOP to opt out."
)


def ensure_demo_booking_templates() -> None:
    MessageTemplate.objects.get_or_create(
        key=ADMIN_ALERT_KEY,
        channel=MessageTemplate.Channel.EMAIL,
        defaults={
            "category": MessageTemplate.Category.UTILITY,
            "approval_status": MessageTemplate.ApprovalStatus.APPROVED,
            "is_active": True,
            "body_preview": (
                "New demo booking request for {{course_title}} on {{preferred_date}} "
                "({{preferred_time_band}}). Enquiry phone: {{phone}}."
            ),
            "variable_names": [
                "course_title",
                "preferred_date",
                "preferred_time_band",
                "phone",
                "parent_name",
            ],
        },
    )
    MessageTemplate.objects.get_or_create(
        key=CONFIRM_KEY,
        channel=MessageTemplate.Channel.EMAIL,
        defaults={
            "category": MessageTemplate.Category.UTILITY,
            "approval_status": MessageTemplate.ApprovalStatus.APPROVED,
            "is_active": True,
            "body_preview": (
                "Hello {{parent_name}}, your demo class for {{course_title}} "
                "is confirmed for {{confirmed_slot}}."
            ),
            "variable_names": ["parent_name", "course_title", "confirmed_slot"],
        },
    )
    MessageTemplate.objects.get_or_create(
        key=CONFIRM_KEY,
        channel=MessageTemplate.Channel.WHATSAPP,
        defaults={
            "category": MessageTemplate.Category.UTILITY,
            "approval_status": MessageTemplate.ApprovalStatus.DRAFT,
            "is_active": True,
            "name_on_provider": "",
            "body_preview": WHATSAPP_CONFIRM_META_BODY,
            "variable_names": ["parent_name", "course_title", "confirmed_slot"],
        },
    )


def validate_preferred_date(value: date) -> None:
    today = timezone.localdate()
    if value <= today:
        raise ValueError("preferred_date must be in the future.")
    if value > today + timedelta(days=60):
        raise ValueError("preferred_date must be within 60 days.")


def get_demo_booking_alert_recipient() -> User | None:
    email = (getattr(settings, "DEMO_BOOKING_ALERT_EMAIL", "") or "").strip()
    if email:
        user = User.objects.filter(email__iexact=email).first()
        if user:
            return user
    return (
        User.objects.filter(role=User.Role.ADMIN, is_active=True)
        .order_by("date_joined")
        .first()
    )


def resolve_enquiry_contact_user(enquiry: AdmissionEnquiry) -> User | None:
    """
    Resolve or create a lightweight User for notify().
    No GuardianProfile required — notify defaults to email when prefs are absent.
    """
    email = (enquiry.email or "").strip()
    phone = (enquiry.phone or "").strip() or None
    if phone and len(phone) > 15:
        phone = phone[:15]

    if email:
        user = User.objects.filter(email__iexact=email).first()
        if user:
            if phone and not user.phone:
                User.objects.filter(pk=user.pk, phone__isnull=True).update(phone=phone)
                user.refresh_from_db()
            return user

    if phone:
        user = User.objects.filter(phone=phone).first()
        if user:
            if email and not user.email:
                User.objects.filter(pk=user.pk).update(email=email)
                user.refresh_from_db()
            return user

    if not email and not phone:
        return None

    username = f"demo_{uuid.uuid4().hex[:12]}"
    user = User(
        username=username,
        email=email or "",
        phone=phone,
        role=User.Role.GUARDIAN,
    )
    user.set_unusable_password()
    user.save()
    return user


@transaction.atomic
def create_demo_booking(
    *,
    enquiry_data: dict,
    course: Course,
    branch: Branch | None,
    preferred_date: date,
    preferred_time_band: str,
    alternative_note: str = "",
) -> DemoBooking:
    validate_preferred_date(preferred_date)
    ensure_demo_booking_templates()

    enquiry = AdmissionEnquiry.objects.create(**enquiry_data)
    booking = DemoBooking.objects.create(
        enquiry=enquiry,
        course=course,
        branch=branch,
        preferred_date=preferred_date,
        preferred_time_band=preferred_time_band,
        alternative_note=alternative_note or "",
        status=DemoBooking.Status.REQUESTED,
    )

    recipient = get_demo_booking_alert_recipient()
    if recipient and recipient.email:
        notify(
            event_key=ADMIN_ALERT_KEY,
            recipient=recipient,
            student=None,
            variables={
                "course_title": course.title,
                "preferred_date": str(preferred_date),
                "preferred_time_band": preferred_time_band,
                "phone": enquiry.phone,
                "parent_name": enquiry.parent_name or enquiry.student_name,
            },
            category=Message.Category.TRANSACTIONAL,
            idempotency_key=f"demo_booking:{booking.pk}:admin_alert",
        )
    else:
        logger.warning(
            "No admin recipient for demo booking alert (booking=%s)", booking.pk
        )

    return booking


@transaction.atomic
def confirm_demo_booking(
    *,
    booking: DemoBooking,
    confirmed_slot_at,
    actor: User,
    notes: str = "",
) -> DemoBooking:
    if booking.status not in (
        DemoBooking.Status.REQUESTED,
        DemoBooking.Status.CONFIRMED,
    ):
        raise ValueError(f"Cannot confirm booking in status {booking.status}.")

    before = {
        "status": booking.status,
        "confirmed_slot_at": (
            booking.confirmed_slot_at.isoformat() if booking.confirmed_slot_at else None
        ),
    }
    booking.status = DemoBooking.Status.CONFIRMED
    booking.confirmed_slot_at = confirmed_slot_at
    booking.handled_by = actor
    if notes:
        booking.notes = (booking.notes + "\n" if booking.notes else "") + notes
    booking.save()

    log_audit_event(
        actor=actor,
        action="demo_booking.status_changed",
        target=booking,
        before_state=before,
        after_state={
            "status": booking.status,
            "confirmed_slot_at": confirmed_slot_at.isoformat(),
        },
    )

    ensure_demo_booking_templates()
    contact = resolve_enquiry_contact_user(booking.enquiry)
    if contact and (contact.email or contact.phone):
        notify(
            event_key=CONFIRM_KEY,
            recipient=contact,
            student=None,
            variables={
                "parent_name": booking.enquiry.parent_name
                or booking.enquiry.student_name,
                "course_title": booking.course.title,
                "confirmed_slot": timezone.localtime(confirmed_slot_at).strftime(
                    "%Y-%m-%d %H:%M"
                ),
            },
            category=Message.Category.TRANSACTIONAL,
            idempotency_key=f"demo_booking:{booking.pk}:confirmed",
        )
    else:
        logger.warning(
            "No contact user/email for demo confirmation (booking=%s)", booking.pk
        )

    return booking


@transaction.atomic
def set_demo_booking_status(
    *,
    booking: DemoBooking,
    status: str,
    actor: User,
    notes: str = "",
) -> DemoBooking:
    before = {"status": booking.status}
    booking.status = status
    if notes:
        booking.notes = (booking.notes + "\n" if booking.notes else "") + notes
    booking.handled_by = actor
    booking.save()
    log_audit_event(
        actor=actor,
        action="demo_booking.status_changed",
        target=booking,
        before_state=before,
        after_state={"status": status},
    )
    return booking
