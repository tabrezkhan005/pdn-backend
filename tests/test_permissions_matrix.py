"""
Parametrized endpoint × role matrix. Keep in sync with docs/PERMISSIONS.md.
"""

import datetime

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.academics.models import Certificate
from apps.fees.models import Payment


def _auth(client, user):
    client.force_authenticate(user=user)
    return client


def _codes_ok(resp, expected):
    if isinstance(expected, list | tuple | set):
        return resp.status_code in expected
    return resp.status_code == expected


@pytest.mark.django_db
@pytest.mark.parametrize(
    "role,expected",
    [
        ("admin", 200),
        ("teacher", 200),
        ("other_teacher", 404),
        ("guardian", 403),
        ("other_guardian", 403),  # role gate before object scope
        ("student", 403),
        ("anonymous", (401, 403)),
    ],
)
def test_matrix_bulk_mark(with_student_users, role, expected, settings):
    settings.USE_FAKE_PAYMENT_GATEWAY = True
    ctx = with_student_users
    client = APIClient()
    url = reverse("session-bulk-mark", args=[ctx["session"].id])
    payload = {
        "attendances": [
            {"student_id": str(ctx["student"].id), "status": "PRESENT", "note": ""}
        ]
    }
    users = {
        "admin": ctx["admin"],
        "teacher": ctx["teacher"],
        "other_teacher": ctx["other_teacher"],
        "guardian": ctx["guardian"],
        "other_guardian": ctx["other_guardian"],
        "student": ctx["student_user"],
        "anonymous": None,
    }
    user = users[role]
    if user:
        _auth(client, user)
    resp = client.post(url, payload, format="json")
    assert _codes_ok(resp, expected), (role, resp.status_code, resp.data)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "role,expected",
    [
        ("admin", 200),
        ("teacher", 403),
        ("other_teacher", 403),
        ("guardian", 200),
        ("other_guardian", 403),
        ("student", 200),
        ("anonymous", (401, 403)),
    ],
)
def test_matrix_create_order(with_student_users, payment_setup, role, expected, settings):
    settings.USE_FAKE_PAYMENT_GATEWAY = True
    # Align payment_setup student with permission fixture student when possible
    student = payment_setup["student"]
    # Ensure student has login for student-role case
    ctx = with_student_users
    # Use payment_setup's invoice/student; map roles onto users that relate to that student
    client = APIClient()
    url = reverse("payment-create-order")
    body = {
        "student_id": str(student.id),
        "invoice_ids": [str(payment_setup["invoice"].id)],
        "amount_paise": 1000,
    }

    # Attach student login to payment student for the student role
    if role == "student":
        from apps.accounts.models import User

        su = User.objects.create_user(username="pay_student", role=User.Role.STUDENT)
        student.user = su
        student.save()
        user = su
    elif role == "admin":
        user = payment_setup["admin"]
    elif role == "guardian":
        user = payment_setup["guardian_user"]
    elif role == "other_guardian":
        user = payment_setup["other_guardian"]
    elif role == "teacher":
        user = ctx["teacher"]
    elif role == "other_teacher":
        user = ctx["other_teacher"]
    else:
        user = None

    if user:
        _auth(client, user)
    resp = client.post(url, body, format="json")
    assert _codes_ok(resp, expected), (role, resp.status_code, getattr(resp, "data", None))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "role,expected",
    [
        ("admin", 200),
        ("teacher", 404),
        ("guardian", 200),
        ("other_guardian", 404),
        ("anonymous", (401, 403)),
    ],
)
def test_matrix_confirm_order(with_student_users, payment_setup, role, expected, settings):
    settings.USE_FAKE_PAYMENT_GATEWAY = True
    payment = Payment.objects.create(
        student=payment_setup["student"],
        amount_paise=1000,
        method=Payment.Method.ONLINE,
        status=Payment.Status.CREATED,
        razorpay_order_id=f"order_matrix_{role}",
    )
    client = APIClient()
    url = reverse("payment-confirm-order")
    body = {
        "razorpay_order_id": payment.razorpay_order_id,
        "razorpay_payment_id": "pay_x",
        "razorpay_signature": "fake_valid_signature",
    }
    users = {
        "admin": payment_setup["admin"],
        "teacher": with_student_users["teacher"],
        "guardian": payment_setup["guardian_user"],
        "other_guardian": payment_setup["other_guardian"],
        "anonymous": None,
    }
    user = users[role]
    if user:
        _auth(client, user)
    resp = client.post(url, body, format="json")
    assert _codes_ok(resp, expected), (role, resp.status_code, getattr(resp, "data", None))


@pytest.mark.django_db
@pytest.mark.parametrize(
    "role,expected",
    [
        ("admin", 201),
        ("teacher", 403),
        ("guardian", 403),
        ("student", 403),
        ("anonymous", (401, 403)),
    ],
)
def test_matrix_issue_certificate(with_student_users, setup_data, role, expected):
    import uuid
    from unittest.mock import MagicMock, patch

    client = APIClient()
    url = reverse("issue-certificate")
    body = {
        "student_id": str(setup_data["student"].id),
        "course_id": str(setup_data["course"].id),
    }
    users = {
        "admin": with_student_users["admin"],
        "teacher": with_student_users["teacher"],
        "guardian": with_student_users["guardian"],
        "student": with_student_users["student_user"],
        "anonymous": None,
    }
    user = users[role]
    if user:
        _auth(client, user)
    with patch("apps.academics.services_certificates.issue_certificate") as mock_issue:
        mock_cert = MagicMock()
        mock_cert.id = uuid.uuid4()
        mock_cert.pdf_file.url = "/media/x.pdf"
        mock_issue.return_value = mock_cert
        resp = client.post(url, body, format="json")
    assert _codes_ok(resp, expected), (role, resp.status_code)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "role,expected",
    [
        ("admin", 200),
        ("teacher", 403),
        ("guardian", 403),
        ("anonymous", (401, 403)),
    ],
)
def test_matrix_broadcasts_list(with_student_users, role, expected):
    client = APIClient()
    url = reverse("broadcast-list")
    users = {
        "admin": with_student_users["admin"],
        "teacher": with_student_users["teacher"],
        "guardian": with_student_users["guardian"],
        "anonymous": None,
    }
    user = users[role]
    if user:
        _auth(client, user)
    resp = client.get(url)
    assert _codes_ok(resp, expected), (role, resp.status_code)


@pytest.mark.django_db
def test_matrix_public_certificate_verify_anonymous(setup_data):
    cert = Certificate.objects.create(
        student=setup_data["student"],
        course=setup_data["course"],
        issue_date=datetime.date.today(),
        certificate_number="PDN-MX-0001",
        verification_token="verify-token-mx-0001",
    )
    client = APIClient()
    url = reverse("verify-certificate", kwargs={"certificate_id": str(cert.id)})
    resp = client.get(url)
    assert resp.status_code == 200
    assert "student_name" not in resp.json()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "role,expected",
    [
        ("admin", 201),
        ("teacher", 201),
        ("guardian", 201),
        ("student", 201),
        ("anonymous", 201),
    ],
)
def test_matrix_demo_booking_post(with_student_users, setup_data, role, expected, settings):
    settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]["demo_booking"] = "100/minute"
    from unittest.mock import patch

    from django.utils import timezone

    client = APIClient()
    users = {
        "admin": with_student_users["admin"],
        "teacher": with_student_users["teacher"],
        "guardian": with_student_users["guardian"],
        "student": with_student_users["student_user"],
        "anonymous": None,
    }
    user = users[role]
    if user:
        _auth(client, user)
    phones = {
        "admin": "+919811100001",
        "teacher": "+919811100002",
        "guardian": "+919811100003",
        "student": "+919811100004",
        "anonymous": "+919811100005",
    }
    body = {
        "student_name": "Matrix Child",
        "parent_name": "Matrix Parent",
        "email": f"matrix-{role}@example.com",
        "phone": phones[role],
        "course": setup_data["course"].slug,
        "preferred_date": str(timezone.localdate() + datetime.timedelta(days=10)),
        "preferred_time_band": "MORNING",
        "consent_given": True,
        "website": "",
    }
    with patch("apps.communications.demo_bookings.notify"):
        resp = client.post(reverse("demo-booking-list"), body, format="json")
    assert _codes_ok(resp, expected), (role, resp.status_code, getattr(resp, "data", None))


@pytest.mark.django_db
def test_matrix_public_gallery_get_anonymous():
    client = APIClient()
    resp = client.get(reverse("galleryitem-list"))
    assert resp.status_code == 200
