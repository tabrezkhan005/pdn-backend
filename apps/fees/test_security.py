"""STAGE 1: payment order creation and confirm scoping."""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.fees.models import Payment


@pytest.mark.django_db
def test_create_order_role_and_amount_rules(payment_setup, setup_data, settings):
    settings.USE_FAKE_PAYMENT_GATEWAY = True
    client = APIClient()
    student = payment_setup["student"]
    invoice = payment_setup["invoice"]
    url = reverse("payment-create-order")
    teacher = setup_data["staff"].user

    # Teacher cannot create online orders
    client.force_authenticate(user=teacher)
    resp = client.post(
        url,
        {
            "student_id": str(student.id),
            "invoice_ids": [str(invoice.id)],
        },
        format="json",
    )
    assert resp.status_code == 403

    # Other guardian cannot
    client.force_authenticate(user=payment_setup["other_guardian"])
    resp = client.post(
        url,
        {
            "student_id": str(student.id),
            "invoice_ids": [str(invoice.id)],
        },
        format="json",
    )
    assert resp.status_code == 403

    # Omitting invoice_ids is rejected
    client.force_authenticate(user=payment_setup["guardian_user"])
    resp = client.post(
        url,
        {"student_id": str(student.id), "amount_paise": 1000},
        format="json",
    )
    assert resp.status_code == 400
    assert "invoice" in str(resp.data).lower()

    # Tampered / overpayment amount rejected
    resp = client.post(
        url,
        {
            "student_id": str(student.id),
            "invoice_ids": [str(invoice.id)],
            "amount_paise": invoice.balance_paise + 1,
        },
        format="json",
    )
    assert resp.status_code == 400

    # Valid: server computes full balance when amount omitted
    resp = client.post(
        url,
        {
            "student_id": str(student.id),
            "invoice_ids": [str(invoice.id)],
        },
        format="json",
    )
    assert resp.status_code == 200
    assert resp.data["amount_paise"] == invoice.balance_paise

    # Valid partial amount <= balance
    resp = client.post(
        url,
        {
            "student_id": str(student.id),
            "invoice_ids": [str(invoice.id)],
            "amount_paise": 10000,
        },
        format="json",
    )
    assert resp.status_code == 200
    assert resp.data["amount_paise"] == 10000

    # Admin allowed
    client.force_authenticate(user=payment_setup["admin"])
    resp = client.post(
        url,
        {
            "student_id": str(student.id),
            "invoice_ids": [str(invoice.id)],
            "amount_paise": 5000,
        },
        format="json",
    )
    assert resp.status_code == 200


@pytest.mark.django_db
def test_confirm_order_cross_family_404(payment_setup, setup_data, settings):
    settings.USE_FAKE_PAYMENT_GATEWAY = True
    payment = Payment.objects.create(
        student=payment_setup["student"],
        amount_paise=50000,
        method=Payment.Method.ONLINE,
        status=Payment.Status.CREATED,
        razorpay_order_id="order_scope_probe",
    )

    client = APIClient()
    url = reverse("payment-confirm-order")
    body = {
        "razorpay_order_id": payment.razorpay_order_id,
        "razorpay_payment_id": "pay_x",
        "razorpay_signature": "fake_valid_signature",
    }

    # Other guardian probing → 404 (no leakage)
    client.force_authenticate(user=payment_setup["other_guardian"])
    assert client.post(url, body, format="json").status_code == 404

    # Teacher probing → 404
    client.force_authenticate(user=setup_data["staff"].user)
    assert client.post(url, body, format="json").status_code == 404

    # Own guardian → 200
    client.force_authenticate(user=payment_setup["guardian_user"])
    assert client.post(url, body, format="json").status_code == 200
