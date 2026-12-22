"""Mobile push (FCM) + in-app notification inbox."""

from __future__ import annotations

import json
import logging

import firebase_admin
from celery import shared_task
from django.conf import settings
from django.db import transaction
from firebase_admin import credentials, messaging

from .models import AppNotification, Device, MessageTemplate

logger = logging.getLogger(__name__)

# Events that should never reach the app inbox (secrets or staff-only alerts).
SILENT_EVENTS = {"otp_delivery", "demo_booking_admin_alert"}


def _student_name(student) -> str:
    return getattr(student, "full_name", "") or "your child"


def copy_for_event(event_key: str, student, variables: dict) -> tuple[str, str]:
    """Human title/body for a notify() event key. Unknown keys become a generic notice."""
    name = _student_name(student)
    match event_key:
        case "attendance_absent":
            return "Absence recorded", f"{name} was marked absent for today's class."
        case "fee_invoice_issued":
            amount = variables.get("amount") or variables.get("total") or ""
            suffix = f" of {amount}" if amount else ""
            return "New fee invoice", f"An invoice{suffix} has been issued for {name}."
        case "fee_receipt_generated":
            return "Payment received", f"Thank you — the receipt for {name} is ready to download."
        case "demo_booking_confirmed":
            return "Demo class confirmed", "Your demo class booking has been confirmed."
        case _:
            template = MessageTemplate.objects.filter(key=event_key).exclude(body_preview="").first()
            title = variables.get("title") or "New notice from PDN"
            body = variables.get("body") or (template.body_preview if template else "")
            return str(title), str(body)


def record_and_push(user, event_key: str, title: str, body: str = "", student=None, data=None):
    """Store an inbox entry and queue an FCM push after the current transaction commits."""
    if user is None or event_key in SILENT_EVENTS:
        return None
    note = AppNotification.objects.create(
        user=user, student=student, event_key=event_key, title=title, body=body, data=data or {}
    )
    transaction.on_commit(lambda: send_push_task.delay(note.id))
    return note


@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def send_push_task(self, notification_id: int):
    note = AppNotification.objects.filter(id=notification_id).select_related("user").first()
    if note is None:
        return 0
    try:
        return deliver(note)
    except (messaging.UnregisteredError, ValueError):
        logger.exception("Push %s rejected", notification_id)
        return 0
    except Exception as exc:
        raise self.retry(exc=exc) from exc


_app = None


def _firebase_app():
    global _app
    if _app is not None:
        return _app
    raw = getattr(settings, "FIREBASE_CREDENTIALS_JSON", "") or ""
    path = getattr(settings, "FIREBASE_CREDENTIALS_FILE", "") or ""
    if raw:
        info = json.loads(raw)
        cred = credentials.Certificate(info)
    elif path:
        cred = credentials.Certificate(path)
    else:
        return None
    _app = firebase_admin.initialize_app(cred, name="pdn-push")
    return _app


def deliver(note: AppNotification) -> int:
    """Send one inbox entry to all of the user's devices. Returns the number delivered."""
    fids = list(Device.objects.filter(user=note.user).values_list("token", flat=True))
    if not fids:
        return 0
    app = _firebase_app()
    if app is None:
        logger.info("FCM disabled (no FIREBASE_CREDENTIALS_FILE); would push %r to %d devices", note.title, len(fids))
        return 0
    data = {k: str(v) for k, v in {**note.data, "event_key": note.event_key, "id": note.id}.items()}
    result = messaging.send_each_for_multicast(
        messaging.MulticastMessage(
            fids=fids,
            notification=messaging.Notification(title=note.title, body=note.body),
            data=data,
        ),
        app=app,
    )
    stale = [
        fids[i]
        for i, resp in enumerate(result.responses)
        if not resp.success and isinstance(resp.exception, messaging.UnregisteredError)
    ]
    if stale:
        Device.objects.filter(token__in=stale).delete()
    return result.success_count
