from datetime import date, time

import pytest
from django.utils import timezone

from apps.academics.models import ClassSession, Enrollment, Holiday
from apps.academics.services import enroll_student, generate_sessions
from apps.accounts.models import StudentProfile


@pytest.mark.django_db
def test_generate_sessions_idempotency_and_holidays(setup_data):
    batch = setup_data["batch"]
    branch = setup_data["branch"]

    # 2026-10-05 is a Monday
    from_date = date(2026, 10, 5)
    to_date = date(2026, 10, 11) # Sun

    # Create holiday on Wednesday
    Holiday.objects.create(date=date(2026, 10, 7), branch=branch, reason="Festival")

    sessions = generate_sessions(batch, from_date, to_date)
    # Should only create 1 session (Monday) because Wednesday is a holiday
    assert len(sessions) == 1
    assert sessions[0].starts_at.weekday() == 0

    # Test timezone correctness
    assert sessions[0].starts_at.tzinfo == timezone.get_current_timezone()
    assert sessions[0].starts_at.time() == time(17, 0)

    # Test idempotency
    sessions_again = generate_sessions(batch, from_date, to_date)
    assert len(sessions_again) == 0
    assert ClassSession.objects.filter(batch=batch).count() == 1

@pytest.mark.django_db
def test_capacity_enforcement(setup_data):
    batch = setup_data["batch"]
    student = setup_data["student"]
    staff = setup_data["staff"]

    # Enroll first student (capacity is 1)
    enrollment1 = enroll_student(student, batch, staff.user)
    assert enrollment1.status == Enrollment.Status.ACTIVE

    # Create second student
    student2 = StudentProfile.objects.create(
        full_name="Test Student 2",
        guardian=student.guardian,
        branch=student.branch,
        student_id="PDN-TST-26-0002"
    )

    # Attempt to enroll second student should fail
    with pytest.raises(ValueError, match="is full"):
        enroll_student(student2, batch, staff.user)

@pytest.mark.django_db
def test_certificate_verification(client, setup_data):
    student = setup_data["student"]
    course = setup_data["course"]

    import datetime

    from django.urls import reverse

    from apps.academics.models import Certificate

    cert = Certificate.objects.create(
        student=student,
        course=course,
        issue_date=datetime.date.today(),
        certificate_number="PDN-TEST-0001",
        verification_token="verify-token-test-0001",
    )

    url = reverse("verify-certificate", kwargs={"certificate_id": str(cert.id)})
    response = client.get(url)

    assert response.status_code == 200
    data = response.json()
    assert "student_name" not in data
    assert data["title"] == course.title
    assert data["status"] == "VERIFIED"
    assert response["X-Robots-Tag"] == "noindex, nofollow"

    # Invalid UUID → same INVALID envelope (no enumeration)
    url_invalid = reverse("verify-certificate", kwargs={"certificate_id": "invalid-uuid"})
    response_invalid = client.get(url_invalid)
    assert response_invalid.status_code == 200
    assert response_invalid.json()["status"] == "INVALID"

    # verification_token also resolves
    by_token = reverse(
        "verify-certificate",
        kwargs={"certificate_id": cert.verification_token},
    )
    assert client.get(by_token).json()["status"] == "VERIFIED"

    # Legacy ?code= alias
    legacy = reverse("legacy-certificate-verify")
    assert client.get(legacy, {"code": cert.verification_token}).json()["status"] == "VERIFIED"

@pytest.mark.django_db
def test_issue_certificate(client, setup_data):
    student = setup_data["student"]
    course = setup_data["course"]

    from django.urls import reverse

    from apps.accounts.models import User

    admin = User.objects.create_user(username="cert_admin", role=User.Role.ADMIN)
    client.force_login(admin)

    url = reverse("issue-certificate")

    import uuid
    from unittest.mock import MagicMock, patch

    with patch("apps.academics.services_certificates.issue_certificate") as mock_issue:
        mock_cert = MagicMock()
        mock_cert.id = uuid.uuid4()
        mock_cert.certificate_number = "PDN-2026-0001"
        mock_cert.pdf_file = MagicMock(url="/media/certificates/dummy.pdf")
        mock_issue.return_value = mock_cert

        response = client.post(url, data={
            "student_id": str(student.id),
            "course_id": str(course.id)
        }, content_type="application/json")

        assert response.status_code == 201
        data = response.json()
        assert "id" in data
        assert "pdf_url" in data
        assert mock_issue.called
