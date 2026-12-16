"""STAGE 1: certificate issue role + public verification privacy."""

import datetime
import uuid

import pytest
from django.urls import reverse

from apps.academics.models import Certificate
from apps.accounts.models import User


@pytest.mark.django_db
def test_issue_certificate_requires_admin_role_not_is_staff(client, setup_data):
    student = setup_data["student"]
    course = setup_data["course"]
    staff = setup_data["staff"]

    # Staff with is_staff=True but role STAFF must be denied
    staff.user.is_staff = True
    staff.user.role = User.Role.STAFF
    staff.user.save()
    client.force_login(staff.user)

    url = reverse("issue-certificate")
    resp = client.post(
        url,
        data={"student_id": str(student.id), "course_id": str(course.id)},
        content_type="application/json",
    )
    assert resp.status_code == 403

    # Real ADMIN (is_staff irrelevant)
    admin = User.objects.create_user(username="real_admin", role=User.Role.ADMIN, is_staff=False)
    client.force_login(admin)
    from unittest.mock import MagicMock, patch

    with patch("apps.academics.services_certificates.issue_certificate") as mock_issue:
        mock_cert = MagicMock()
        mock_cert.id = uuid.uuid4()
        mock_cert.certificate_number = "PDN-2026-0099"
        mock_cert.pdf_file = MagicMock(url="/media/certificates/dummy.pdf")
        mock_issue.return_value = mock_cert
        resp = client.post(
            url,
            data={"student_id": str(student.id), "course_id": str(course.id)},
            content_type="application/json",
        )
        assert resp.status_code == 201


@pytest.mark.django_db
def test_public_certificate_verify_hides_name_and_is_uniform(client, setup_data, settings):
    settings.CERTIFICATE_PUBLIC_SHOW_STUDENT_NAME = False
    student = setup_data["student"]
    course = setup_data["course"]

    cert = Certificate.objects.create(
        student=student,
        course=course,
        issue_date=datetime.date.today(),
        certificate_number="PDN-SEC-0001",
        verification_token="verify-token-sec-0001",
    )

    url = reverse("verify-certificate", kwargs={"certificate_id": str(cert.id)})
    resp = client.get(url)
    assert resp.status_code == 200
    assert resp["X-Robots-Tag"] == "noindex, nofollow"
    data = resp.json()
    assert "student_name" not in data
    assert data["status"] == "VERIFIED"
    assert data["certificate_type"] == "COURSE"
    assert data["title"] == course.title
    assert data["issue_date"] == str(cert.issue_date)
    assert data["school_name"]
    public_keys = set(data.keys())

    # Unknown token → identical shape
    unknown = reverse(
        "verify-certificate",
        kwargs={"certificate_id": str(uuid.uuid4())},
    )
    resp2 = client.get(unknown)
    assert resp2.status_code == 200
    assert resp2["X-Robots-Tag"] == "noindex, nofollow"
    data2 = resp2.json()
    assert set(data2.keys()) == public_keys
    assert data2["status"] == "INVALID"
    assert "student_name" not in data2

    # Malformed id → same INVALID envelope
    bad = reverse("verify-certificate", kwargs={"certificate_id": "not-a-uuid"})
    resp3 = client.get(bad)
    assert resp3.status_code == 200
    assert set(resp3.json().keys()) == public_keys
    assert resp3.json()["status"] == "INVALID"


@pytest.mark.django_db
def test_public_certificate_can_show_name_when_setting_on(client, setup_data, settings):
    settings.CERTIFICATE_PUBLIC_SHOW_STUDENT_NAME = True
    cert = Certificate.objects.create(
        student=setup_data["student"],
        course=setup_data["course"],
        issue_date=datetime.date.today(),
        certificate_number="PDN-SEC-0002",
        verification_token="verify-token-sec-0002",
    )
    url = reverse("verify-certificate", kwargs={"certificate_id": str(cert.id)})
    data = client.get(url).json()
    assert data["student_name"] == setup_data["student"].full_name
