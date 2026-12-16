import json
import logging

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.services import log_audit_event

from .gateways import get_gateway
from .models import (
    Adjustment,
    Allocation,
    Invoice,
    Payment,
    PaymentEvent,
    Refund,
)

logger = logging.getLogger(__name__)


def create_payment_order(student, invoice_ids, amount_paise=None):
    """
    Creates a Payment record and corresponding Razorpay Order.

    Amount is always derived/validated server-side from invoice balances.
    invoice_ids are required. If amount_paise is omitted, pay the full balance.
    """
    if not invoice_ids:
        raise ValueError("invoice_ids are required")

    invoice_id_list = list(invoice_ids)
    invoices = list(Invoice.objects.filter(id__in=invoice_id_list, student=student))
    if len(invoices) != len({str(i) for i in invoice_id_list}):
        raise ValueError("One or more invoice_ids are invalid for this student")

    total_balance = sum(inv.balance_paise for inv in invoices)
    if total_balance <= 0:
        raise ValueError("Selected invoices have no outstanding balance")

    if amount_paise is None:
        amount_paise = total_balance
    else:
        amount_paise = int(amount_paise)
        if amount_paise <= 0:
            raise ValueError("amount_paise must be positive")
        if amount_paise > total_balance:
            raise ValueError("Payment amount cannot exceed total invoice balance.")

    with transaction.atomic():
        payment = Payment.objects.create(
            student=student,
            amount_paise=amount_paise,
            method=Payment.Method.ONLINE,
            status=Payment.Status.CREATED,
        )

        gateway = get_gateway()
        receipt_ref = f"PDN_PAY_{payment.id}"
        order_id = gateway.create_order(
            amount_paise=amount_paise,
            receipt_ref=receipt_ref,
            notes={"payment_id": str(payment.id)},
        )

        payment.razorpay_order_id = order_id
        payment.save(update_fields=["razorpay_order_id"])

    return payment


def handle_payment_webhook(raw_payload_bytes, signature_header):
    """
    Idempotent webhook handler.

    PaymentEvent uniqueness is enforced inside the transaction; concurrent
    duplicates raise IntegrityError and return without side effects.
    Celery / notifications are deferred via transaction.on_commit.
    """
    gateway = get_gateway()
    if not gateway.verify_webhook_signature(raw_payload_bytes, signature_header):
        raise ValueError("Invalid signature")

    payload = json.loads(raw_payload_bytes)
    event_id = payload.get("id")
    event_type = payload.get("event")

    payment_data = payload.get("payload", {}).get("payment", {}).get("entity", {})
    order_id = payment_data.get("order_id")

    if not order_id:
        return

    with transaction.atomic():
        if event_id and PaymentEvent.objects.filter(event_id=event_id).exists():
            return

        payment = (
            Payment.objects.select_for_update()
            .filter(razorpay_order_id=order_id)
            .first()
        )
        if not payment:
            return

        try:
            event = PaymentEvent.objects.create(
                payment=payment,
                source=PaymentEvent.Source.WEBHOOK,
                event_id=event_id,
                event_type=event_type,
                raw_payload=payload,
            )
        except IntegrityError:
            # Concurrent duplicate of the same event_id — no side effects.
            return

        try:
            if event_type in ("payment.captured", "order.paid"):
                _process_successful_payment(payment, payment_data)
            elif event_type == "payment.failed":
                payment.status = Payment.Status.FAILED
                payment.failure_reason = payment_data.get(
                    "error_description", "Unknown error"
                )
                payment.save(update_fields=["status", "failure_reason"])

            event.processed_at = timezone.now()
            event.save(update_fields=["processed_at"])
        except Exception as e:
            event.processing_error = str(e)
            event.save(update_fields=["processing_error"])
            raise


def apply_captured_payment_from_gateway(
    payment, rzp_payment_entity, *, source, event_id, event_type="payment.captured"
):
    """
    Shared capture path used by webhooks and reconciliation (idempotent on event_id).
    """
    with transaction.atomic():
        if event_id and PaymentEvent.objects.filter(event_id=event_id).exists():
            return payment

        payment = Payment.objects.select_for_update().get(pk=payment.pk)
        try:
            event = PaymentEvent.objects.create(
                payment=payment,
                source=source,
                event_id=event_id,
                event_type=event_type,
                raw_payload=rzp_payment_entity,
            )
        except IntegrityError:
            return payment

        _process_successful_payment(payment, rzp_payment_entity)
        event.processed_at = timezone.now()
        event.save(update_fields=["processed_at"])
        return payment


def _process_successful_payment(payment, rzp_payment_entity):
    if payment.status in (
        Payment.Status.CAPTURED,
        Payment.Status.REFUNDED,
        Payment.Status.PARTIALLY_REFUNDED,
    ):
        return

    payment.razorpay_payment_id = rzp_payment_entity.get("id")
    payment.razorpay_method_detail = rzp_payment_entity.get("method") or ""
    payment.captured_at = timezone.now()

    amount_paid = rzp_payment_entity.get("amount")

    if amount_paid != payment.amount_paise:
        payment.is_amount_mismatch = True
        payment.status = Payment.Status.CAPTURED
        payment.save()
        return

    payment.status = Payment.Status.CAPTURED
    payment.save()

    _auto_allocate_payment(payment)

    from .tasks import generate_receipt_task

    payment_id = payment.id

    def _enqueue_receipt():
        try:
            generate_receipt_task.delay(payment_id)
        except Exception:
            logger.exception("Failed to enqueue receipt task for payment %s", payment_id)

    transaction.on_commit(_enqueue_receipt)


def _auto_allocate_payment(payment):
    remaining = payment.amount_paise - payment.refunded_paise

    invoices = Invoice.objects.filter(
        student=payment.student,
        status__in=[
            Invoice.Status.ISSUED,
            Invoice.Status.OVERDUE,
            Invoice.Status.PARTIALLY_PAID,
        ],
    ).order_by("issue_date")

    for inv in invoices:
        if remaining <= 0:
            break

        alloc_amount = min(remaining, inv.balance_paise)
        if alloc_amount > 0:
            Allocation.objects.create(
                payment=payment, invoice=inv, amount_paise=alloc_amount
            )
            inv.paid_paise += alloc_amount
            inv.balance_paise -= alloc_amount
            if inv.balance_paise == 0:
                inv.status = Invoice.Status.PAID
            else:
                inv.status = Invoice.Status.PARTIALLY_PAID
            inv.save(update_fields=["paid_paise", "balance_paise", "status"])
            remaining -= alloc_amount


def record_offline_payment(student, amount_paise, method, user, reference_note=None):
    with transaction.atomic():
        payment = Payment.objects.create(
            student=student,
            amount_paise=amount_paise,
            method=method,
            status=Payment.Status.CAPTURED,
            captured_at=timezone.now(),
            recorded_by=user,
            reference_note=reference_note or "",
        )

        PaymentEvent.objects.create(
            payment=payment,
            source=PaymentEvent.Source.ADMIN,
            event_type="offline_payment",
            raw_payload={
                "amount": amount_paise,
                "method": method,
                "recorded_by": str(user.id),
            },
            processed_at=timezone.now(),
        )

        _auto_allocate_payment(payment)

        log_audit_event(
            actor=user,
            action="RECORDED_OFFLINE_PAYMENT",
            target=payment,
            after_state={"amount": amount_paise, "method": method},
        )

        from .tasks import generate_receipt_task

        payment_id = payment.id

        def _enqueue_receipt():
            try:
                generate_receipt_task.delay(payment_id)
            except Exception:
                logger.exception(
                    "Failed to enqueue receipt task for payment %s", payment_id
                )

        transaction.on_commit(_enqueue_receipt)

        return payment


def refund_payment(payment, amount_paise, user, *, idempotency_key, reason=""):
    """
    Admin-only full or partial refund. Idempotent on idempotency_key.
    """
    amount_paise = int(amount_paise)
    if amount_paise <= 0:
        raise ValueError("Refund amount must be positive")

    existing = Refund.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        return existing

    if payment.status not in (
        Payment.Status.CAPTURED,
        Payment.Status.PARTIALLY_REFUNDED,
    ):
        raise ValueError("Only captured payments can be refunded")

    refundable = payment.amount_paise - payment.refunded_paise
    if amount_paise > refundable:
        raise ValueError("Refund exceeds remaining refundable amount")

    if not payment.razorpay_payment_id and payment.method == Payment.Method.ONLINE:
        raise ValueError("Online payment missing gateway payment id")

    with transaction.atomic():
        payment = Payment.objects.select_for_update().get(pk=payment.pk)
        existing = Refund.objects.filter(idempotency_key=idempotency_key).first()
        if existing:
            return existing

        refundable = payment.amount_paise - payment.refunded_paise
        if amount_paise > refundable:
            raise ValueError("Refund exceeds remaining refundable amount")

        gateway = get_gateway()
        gateway_resp = {"id": f"offline_rfnd_{idempotency_key}"}
        if payment.razorpay_payment_id:
            gateway_resp = gateway.refund_payment(
                payment.razorpay_payment_id, amount_paise=amount_paise
            )

        try:
            refund = Refund.objects.create(
                payment=payment,
                amount_paise=amount_paise,
                gateway_refund_id=str(gateway_resp.get("id", "")),
                idempotency_key=idempotency_key,
                reason=reason,
                created_by=user,
            )
        except IntegrityError:
            return Refund.objects.get(idempotency_key=idempotency_key)

        PaymentEvent.objects.create(
            payment=payment,
            source=PaymentEvent.Source.ADMIN,
            event_id=f"refund_{idempotency_key}",
            event_type="refund.processed",
            raw_payload=gateway_resp,
            processed_at=timezone.now(),
        )

        _reverse_allocations(payment, amount_paise, refund, user)

        payment.refunded_paise += amount_paise
        if payment.refunded_paise >= payment.amount_paise:
            payment.status = Payment.Status.REFUNDED
        else:
            payment.status = Payment.Status.PARTIALLY_REFUNDED
        payment.save(update_fields=["refunded_paise", "status"])

        log_audit_event(
            actor=user,
            action="PAYMENT_REFUND",
            target=payment,
            after_state={
                "refund_id": str(refund.id),
                "amount_paise": amount_paise,
                "idempotency_key": idempotency_key,
            },
        )

        return refund


def _reverse_allocations(payment, amount_paise, refund, user):
    """Reduce invoice paid balances via credit notes, oldest allocation first."""
    remaining = amount_paise
    allocations = payment.allocations.select_related("invoice").order_by("-created_at")
    for alloc in allocations:
        if remaining <= 0:
            break
        take = min(remaining, alloc.amount_paise)
        inv = alloc.invoice
        inv.paid_paise = max(0, inv.paid_paise - take)
        inv.balance_paise = inv.total_paise - inv.paid_paise
        if inv.balance_paise == 0:
            inv.status = Invoice.Status.PAID
        elif inv.paid_paise > 0:
            inv.status = Invoice.Status.PARTIALLY_PAID
        else:
            inv.status = (
                Invoice.Status.OVERDUE
                if inv.status == Invoice.Status.OVERDUE
                else Invoice.Status.ISSUED
            )
        inv.save(update_fields=["paid_paise", "balance_paise", "status"])

        Adjustment.objects.create(
            invoice=inv,
            type=Adjustment.Type.CREDIT,
            amount_paise=take,
            reason=f"Refund {refund.idempotency_key}",
            approved_by=user,
            refund=refund,
        )
        remaining -= take
