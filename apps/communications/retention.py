"""
Retention anonymisation for unconverted enquiries and contact messages (D5).

Admitted students' PII lives on student/guardian records — ENROLLED enquiries
are out of scope for enquiry retention. Default retention: 365 days.
"""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.accounts.services import log_audit_event

from .models import AdmissionEnquiry, ContactMessage

REDACTED = "[redacted]"
REDACTED_PHONE = "redacted"
REDACTED_EMAIL = "redacted@invalid.local"


def retention_days(*, days: int | None = None) -> int:
    if days is not None:
        return int(days)
    return int(getattr(settings, "ENQUIRY_RETENTION_DAYS", 365))


def contact_retention_days(*, days: int | None = None) -> int:
    if days is not None:
        return int(days)
    return int(
        getattr(
            settings,
            "CONTACT_RETENTION_DAYS",
            getattr(settings, "ENQUIRY_RETENTION_DAYS", 365),
        )
    )


def eligible_enquiries(*, days: int | None = None):
    cutoff = timezone.now() - timedelta(days=retention_days(days=days))
    # Unconverted only — ENROLLED kept (student record is source of truth).
    return AdmissionEnquiry.objects.filter(created_at__lt=cutoff).exclude(
        status="ENROLLED"
    )


def eligible_contacts(*, days: int | None = None):
    cutoff = timezone.now() - timedelta(days=contact_retention_days(days=days))
    return ContactMessage.objects.filter(created_at__lt=cutoff)


def _already_anonymized_enquiry(obj: AdmissionEnquiry) -> bool:
    return obj.student_name == REDACTED and obj.phone == REDACTED_PHONE


def _already_anonymized_contact(obj: ContactMessage) -> bool:
    return obj.name == REDACTED and obj.email == REDACTED_EMAIL


def anonymize_enquiry(obj: AdmissionEnquiry) -> bool:
    if _already_anonymized_enquiry(obj):
        return False
    AdmissionEnquiry.objects.filter(pk=obj.pk).update(
        student_name=REDACTED,
        parent_name=REDACTED,
        email="",
        phone=REDACTED_PHONE,
        course_interest="",
        message="",
        internal_notes="",
        status="CLOSED",
    )
    return True


def anonymize_contact(obj: ContactMessage) -> bool:
    if _already_anonymized_contact(obj):
        return False
    ContactMessage.objects.filter(pk=obj.pk).update(
        name=REDACTED,
        email=REDACTED_EMAIL,
        phone="",
        subject=REDACTED,
        message="",
        status="READ",
    )
    return True


def purge_enquiries_and_contacts(
    *,
    dry_run: bool = True,
    days: int | None = None,
    actor=None,
) -> dict[str, int]:
    """
    Anonymise eligible rows. Never deletes rows.
    Returns counts; writes a single AuditLog entry when execute changes rows
    or when dry_run reports candidates (audit after_state marks dry_run).
    """
    enquiries = list(eligible_enquiries(days=days))
    contacts = list(eligible_contacts(days=days))
    # Skip already anonymised from change counts on execute.
    enquiry_ids = [str(e.pk) for e in enquiries if not _already_anonymized_enquiry(e)]
    contact_ids = [str(c.pk) for c in contacts if not _already_anonymized_contact(c)]

    result = {
        "enquiries_eligible": len(enquiry_ids),
        "contacts_eligible": len(contact_ids),
        "enquiries_anonymized": 0,
        "contacts_anonymized": 0,
        "dry_run": int(dry_run),
    }

    if dry_run:
        log_audit_event(
            actor=actor,
            action="communications.retention_dry_run",
            target=None,
            before_state=None,
            after_state={
                "enquiries_eligible": result["enquiries_eligible"],
                "contacts_eligible": result["contacts_eligible"],
                "days": retention_days(days=days),
                "enquiry_ids": enquiry_ids[:50],
                "contact_ids": contact_ids[:50],
            },
        )
        return result

    for obj in enquiries:
        if anonymize_enquiry(obj):
            result["enquiries_anonymized"] += 1
    for obj in contacts:
        if anonymize_contact(obj):
            result["contacts_anonymized"] += 1

    log_audit_event(
        actor=actor,
        action="communications.retention_execute",
        target=None,
        before_state={
            "enquiries_eligible": result["enquiries_eligible"],
            "contacts_eligible": result["contacts_eligible"],
        },
        after_state={
            "enquiries_anonymized": result["enquiries_anonymized"],
            "contacts_anonymized": result["contacts_anonymized"],
            "days": retention_days(days=days),
        },
    )
    return result
