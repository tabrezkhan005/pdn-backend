"""STAGE 1: bulk_mark must be teacher-of-batch or ADMIN only."""

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from apps.attendance.models import Attendance


@pytest.mark.django_db
def test_bulk_mark_denied_for_guardian_student_other_teacher_anon(with_student_users):
    client = APIClient()
    session = with_student_users["session"]
    student = with_student_users["student"]
    url = reverse("session-bulk-mark", args=[session.id])
    payload = {
        "attendances": [{"student_id": str(student.id), "status": "PRESENT", "note": "x"}]
    }

    # Unauthenticated
    assert client.post(url, payload, format="json").status_code in (401, 403)

    # Guardian of the batch student — must NOT mark
    client.force_authenticate(user=with_student_users["guardian"])
    resp = client.post(url, payload, format="json")
    assert resp.status_code == 403
    assert not Attendance.objects.filter(session=session, student=student).exists()

    # Student — must NOT mark
    client.force_authenticate(user=with_student_users["student_user"])
    resp = client.post(url, payload, format="json")
    assert resp.status_code == 403
    assert not Attendance.objects.filter(session=session, student=student).exists()

    # Other teacher (not teacher of this batch) — session out of scope → 404
    client.force_authenticate(user=with_student_users["other_teacher"])
    assert client.post(url, payload, format="json").status_code == 404

    # Batch teacher — allowed
    client.force_authenticate(user=with_student_users["teacher"])
    assert client.post(url, payload, format="json").status_code == 200
    assert Attendance.objects.filter(session=session, student=student, status="PRESENT").exists()

    # Admin — allowed
    Attendance.objects.filter(session=session, student=student).delete()
    client.force_authenticate(user=with_student_users["admin"])
    assert client.post(url, payload, format="json").status_code == 200
