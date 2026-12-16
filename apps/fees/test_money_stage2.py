"""STAGE 2 money correctness: webhooks, receipts, soft-delete, refunds, recon."""

import hashlib
import hmac
import json
import threading
from datetime import date
from unittest.mock import patch

import pytest
from django.db import IntegrityError, connection
from django.db.models.deletion import ProtectedError
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.fees.gateways import get_gateway, reset_fake_gateway
from apps.fees.models import (
    Allocation,
    Invoice,
    Payment,
    PaymentEvent,
    Receipt,
    Refund,
)
from apps.fees.receipts import generate_receipt_pdf
from apps.fees.services_payments import handle_payment_webhook, refund_payment
from apps.fees.services_reconciliation import run_daily_reconciliation


def _sig(body, secret="test_secret"):
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


@pytest.fixture(autouse=True)
def _fake_gw(settings):
    settings.USE_FAKE_PAYMENT_GATEWAY = True
    reset_fake_gateway()
    yield
    reset_fake_gateway()


@pytest.mark.django_db(transaction=True)
def test_webhook_broker_down_still_captures(payment_setup, settings):
    settings.USE_FAKE_PAYMENT_GATEWAY = False
    settings.RAZORPAY_WEBHOOK_SECRET = "test_secret"
    settings.RAZORPAY_KEY_ID = "k"
    settings.RAZORPAY_KEY_SECRET = "s"

    payment = Payment.objects.create(
        student=payment_setup["student"],
        amount_paise=118000,
        method=Payment.Method.ONLINE,
        status=Payment.Status.CREATED,
        razorpay_order_id="order_broker",
    )
    payload = {
        "event": "payment.captured",
        "id": "evt_broker",
        "payload": {
            "payment": {
                "entity": {
                    "id": "pay_broker",
                    "order_id": "order_broker",
                    "amount": 118000,
                    "method": "upi",
                }
            }
        },
    }
    body = json.dumps(payload).encode()

    with patch(
        "apps.fees.tasks.generate_receipt_task.delay",
        side_effect=ConnectionError("broker down"),
    ):
        # on_commit runs after atomic; delay failure must not roll back capture
        handle_payment_webhook(body, _sig(body))

    payment.refresh_from_db()
    assert payment.status == Payment.Status.CAPTURED
    assert PaymentEvent.objects.filter(event_id="evt_broker").count() == 1


@pytest.mark.django_db(transaction=True)
def test_webhook_concurrent_duplicate_event(payment_setup, settings):
    settings.USE_FAKE_PAYMENT_GATEWAY = False
    settings.RAZORPAY_WEBHOOK_SECRET = "test_secret"
    settings.RAZORPAY_KEY_ID = "k"
    settings.RAZORPAY_KEY_SECRET = "s"

    payment = Payment.objects.create(
        student=payment_setup["student"],
        amount_paise=118000,
        method=Payment.Method.ONLINE,
        status=Payment.Status.CREATED,
        razorpay_order_id="order_conc",
    )
    payload = {
        "event": "payment.captured",
        "id": "evt_conc",
        "payload": {
            "payment": {
                "entity": {
                    "id": "pay_conc",
                    "order_id": "order_conc",
                    "amount": 118000,
                    "method": "upi",
                }
            }
        },
    }
    body = json.dumps(payload).encode()
    sig = _sig(body)
    errors = []

    def _run():
        try:
            # Close stale connections in threads
            connection.close()
            with patch("apps.fees.tasks.generate_receipt_task.delay"):
                handle_payment_webhook(body, sig)
        except Exception as e:
            errors.append(e)

    t1 = threading.Thread(target=_run)
    t2 = threading.Thread(target=_run)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert not errors
    assert PaymentEvent.objects.filter(event_id="evt_conc").count() == 1
    payment.refresh_from_db()
    assert payment.status == Payment.Status.CAPTURED


@pytest.mark.django_db
def test_double_receipt_processing_one_row(payment_setup):
    payment = Payment.objects.create(
        student=payment_setup["student"],
        amount_paise=50000,
        method=Payment.Method.ONLINE,
        status=Payment.Status.CAPTURED,
        captured_at=timezone.now(),
        razorpay_order_id="order_rcpt",
        razorpay_payment_id="pay_rcpt",
    )
    with (
        patch("apps.fees.receipts.render_to_string", return_value="<html></html>"),
        patch("apps.fees.receipts.HTML") as html,
        patch("django.db.models.fields.files.FieldFile.save"),
    ):
        html.return_value.write_pdf.return_value = b"%PDF-fake"
        r1 = generate_receipt_pdf(payment)
        r2 = generate_receipt_pdf(payment)
    assert r1.id == r2.id
    assert Receipt.objects.filter(payment=payment).count() == 1


@pytest.mark.django_db
def test_student_with_payments_cannot_hard_delete(payment_setup):
    student = payment_setup["student"]
    Payment.objects.create(
        student=student,
        amount_paise=1000,
        method=Payment.Method.CASH,
        status=Payment.Status.CAPTURED,
        captured_at=timezone.now(),
    )
    with pytest.raises(ProtectedError):
        student.hard_delete()

    # Soft delete still works
    student.delete()
    student.refresh_from_db()
    assert student.is_deleted is True


@pytest.mark.django_db
def test_soft_deleted_invoice_allows_reissue(payment_setup):
    inv = payment_setup["invoice"]
    student = inv.student
    plan = inv.fee_plan
    period_start = inv.period_start or date(2026, 1, 1)
    period_end = inv.period_end or date(2026, 1, 31)
    inv.period_start = period_start
    inv.period_end = period_end
    inv.save()
    inv.delete()  # soft

    Invoice.objects.create(
        student=student,
        guardian=student.guardian,
        fee_plan=plan,
        status=Invoice.Status.ISSUED,
        period_start=period_start,
        period_end=period_end,
        subtotal_paise=100000,
        tax_paise=18000,
        total_paise=118000,
        balance_paise=118000,
        issue_date=date.today(),
    )


@pytest.mark.django_db
def test_refund_full_partial_and_idempotent(payment_setup):
    student = payment_setup["student"]
    invoice = payment_setup["invoice"]
    admin = payment_setup["admin"]

    payment = Payment.objects.create(
        student=student,
        amount_paise=118000,
        method=Payment.Method.ONLINE,
        status=Payment.Status.CAPTURED,
        captured_at=timezone.now(),
        razorpay_order_id="order_rfnd",
        razorpay_payment_id="pay_rfnd",
    )
    Allocation.objects.create(payment=payment, invoice=invoice, amount_paise=118000)
    invoice.paid_paise = 118000
    invoice.balance_paise = 0
    invoice.status = Invoice.Status.PAID
    invoice.save()

    r1 = refund_payment(
        payment, 50000, admin, idempotency_key="rfnd-key-1", reason="partial"
    )
    r2 = refund_payment(
        payment, 50000, admin, idempotency_key="rfnd-key-1", reason="partial"
    )
    assert r1.id == r2.id
    assert Refund.objects.filter(idempotency_key="rfnd-key-1").count() == 1

    payment.refresh_from_db()
    assert payment.refunded_paise == 50000
    assert payment.status == Payment.Status.PARTIALLY_REFUNDED

    invoice.refresh_from_db()
    assert invoice.balance_paise == 50000

    refund_payment(payment, 68000, admin, idempotency_key="rfnd-key-2")
    payment.refresh_from_db()
    assert payment.status == Payment.Status.REFUNDED
    assert payment.refunded_paise == 118000


@pytest.mark.django_db
def test_refund_api_admin_only_double_submit(payment_setup):
    student = payment_setup["student"]
    payment = Payment.objects.create(
        student=student,
        amount_paise=10000,
        method=Payment.Method.ONLINE,
        status=Payment.Status.CAPTURED,
        captured_at=timezone.now(),
        razorpay_payment_id="pay_api",
        razorpay_order_id="order_api",
    )
    client = APIClient()
    url = reverse("payment-refund", args=[payment.id])

    client.force_authenticate(user=payment_setup["guardian_user"])
    assert client.post(url, {"amount_paise": 10000, "idempotency_key": "x"}, format="json").status_code == 403

    client.force_authenticate(user=payment_setup["admin"])
    r1 = client.post(
        url, {"amount_paise": 10000, "idempotency_key": "api-rfnd-1"}, format="json"
    )
    r2 = client.post(
        url, {"amount_paise": 10000, "idempotency_key": "api-rfnd-1"}, format="json"
    )
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.data["id"] == r2.data["id"]
    assert Refund.objects.count() == 1


@pytest.mark.django_db
def test_reconciliation_records_missed_capture(payment_setup):
    student = payment_setup["student"]
    payment = Payment.objects.create(
        student=student,
        amount_paise=118000,
        method=Payment.Method.ONLINE,
        status=Payment.Status.CREATED,
        razorpay_order_id="order_recon_1",
    )
    gw = get_gateway()
    now = int(timezone.now().timestamp())
    gw.register_captured("pay_recon_1", "order_recon_1", 118000, now)

    report = run_daily_reconciliation(report_date=timezone.localdate())
    payment.refresh_from_db()
    assert payment.status == Payment.Status.CAPTURED
    assert report.recorded_missed_count >= 1
    assert PaymentEvent.objects.filter(event_id="recon_pay_recon_1").exists()


@pytest.mark.django_db
def test_fee_statement_scoped(payment_setup):
    student = payment_setup["student"]
    client = APIClient()
    url = reverse("payment-statements")
    params = {
        "student_id": str(student.id),
        "from": "2026-01-01",
        "to": "2026-12-31",
    }

    with patch("apps.fees.services_statements.HTML") as html:
        html.return_value.write_pdf.return_value = b"%PDF-statement"

        client.force_authenticate(user=payment_setup["other_guardian"])
        assert client.get(url, params).status_code == 404

        client.force_authenticate(user=payment_setup["guardian_user"])
        resp = client.get(url, params)
        assert resp.status_code == 200
        assert resp["Content-Type"] == "application/pdf"


@pytest.mark.django_db
def test_active_assignment_unique(fee_setup):
    from apps.fees.models import StudentFeeAssignment

    with pytest.raises(IntegrityError):
        StudentFeeAssignment.objects.create(
            student=fee_setup["student"],
            fee_plan=fee_setup["plan"],
            start_date=date(2026, 2, 1),
            status=StudentFeeAssignment.Status.ACTIVE,
        )
