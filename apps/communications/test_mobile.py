from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.academics.models import Batch, Branch, ClassSession, Course, Enrollment, Level
from apps.accounts.models import GuardianProfile, StaffProfile, StudentProfile, User
from apps.attendance.models import Attendance
from apps.communications.models import AppNotification, Device
from apps.content.models import Resource


@pytest.fixture
def school(db):
    teacher = User.objects.create_user(
        username="m_teacher", email="m_teacher@example.com", password="pass", role=User.Role.STAFF
    )
    staff = StaffProfile.objects.create(user=teacher, is_teacher=True)
    other_teacher = User.objects.create_user(
        username="m_other", email="m_other@example.com", password="pass", role=User.Role.STAFF
    )
    other_staff = StaffProfile.objects.create(user=other_teacher, is_teacher=True)
    branch = Branch.objects.create(
        name="Mobile Studio", slug="mobile-studio", code="MOB", address="1 Lane", phone="+919900000001"
    )
    course = Course.objects.create(title="Kuchipudi M", slug="kuchipudi-m", description="d", duration="1y")
    other_course = Course.objects.create(title="Vocal M", slug="vocal-m", description="d", duration="1y")
    level = Level.objects.create(course=course, name="L1", order=1)
    other_level = Level.objects.create(course=other_course, name="V1", order=1)
    batch = Batch.objects.create(
        course=course, level=level, branch=branch, teacher=staff, name="Mine",
        days_of_week=[0], start_time="17:00", end_time="18:00", capacity=10, mode="OFFLINE",
    )
    other_batch = Batch.objects.create(
        course=other_course, level=other_level, branch=branch, teacher=other_staff, name="Theirs",
        days_of_week=[1], start_time="17:00", end_time="18:00", capacity=10, mode="OFFLINE",
    )
    g_user = User.objects.create_user(
        username="m_guard", email="m_guard@example.com", password="pass", role=User.Role.GUARDIAN
    )
    guardian = GuardianProfile.objects.create(user=g_user)
    s_user = User.objects.create_user(
        username="m_stu", email="m_stu@example.com", password="pass", role=User.Role.STUDENT
    )
    student = StudentProfile.objects.create(
        user=s_user, full_name="Mobile Student", student_id="PDN-M1", branch=branch,
        guardian=guardian, status="ACTIVE",
    )
    Enrollment.objects.create(student=student, batch=batch, status="ACTIVE")
    o_user = User.objects.create_user(
        username="m_out", email="m_out@example.com", password="pass", role=User.Role.STUDENT
    )
    outsider = StudentProfile.objects.create(
        user=o_user, full_name="Other Student", student_id="PDN-M2", branch=branch,
        guardian=guardian, status="ACTIVE",
    )
    Enrollment.objects.create(student=outsider, batch=other_batch, status="ACTIVE")
    return {
        "teacher": teacher, "guardian": g_user, "student": s_user, "outsider": o_user,
        "course": course, "other_course": other_course, "batch": batch,
    }


@pytest.mark.django_db
def test_token_login_refresh_and_bearer_access():
    User.objects.create_user(username="tok", email="tok@example.com", password="pass-123", role=User.Role.STUDENT)
    client = APIClient()
    resp = client.post("/api/v1/auth/token/", {"username": "tok", "password": "pass-123"}, format="json")
    assert resp.status_code == 200
    assert resp.data["user"]["role"] == "STUDENT"

    client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    assert client.get("/api/v1/auth/me/").data["username"] == "tok"

    client.credentials()
    refreshed = client.post("/api/v1/auth/token/refresh/", {"refresh": resp.data["refresh"]}, format="json")
    assert refreshed.status_code == 200 and refreshed.data["access"]

    client.post("/api/v1/auth/token/logout/", {"refresh": refreshed.data["refresh"]}, format="json")
    again = client.post("/api/v1/auth/token/refresh/", {"refresh": refreshed.data["refresh"]}, format="json")
    assert again.status_code == 401


@pytest.mark.django_db
def test_token_login_rejects_bad_password():
    User.objects.create_user(username="tok2", email="tok2@example.com", password="right", role=User.Role.STUDENT)
    resp = APIClient().post("/api/v1/auth/token/", {"username": "tok2", "password": "wrong"}, format="json")
    assert resp.status_code == 400


def test_device_register_and_inbox(school):
    client = APIClient()
    client.force_authenticate(user=school["student"])
    resp = client.post("/api/v1/communications/devices/", {"token": "fcm-abc", "platform": "ANDROID"}, format="json")
    assert resp.status_code == 201
    assert Device.objects.get(token="fcm-abc").user == school["student"]

    AppNotification.objects.create(user=school["student"], event_key="notice", title="Hello")
    AppNotification.objects.create(user=school["guardian"], event_key="notice", title="Not mine")
    listing = client.get("/api/v1/communications/notifications/")
    assert [n["title"] for n in listing.data["results"]] == ["Hello"]
    assert client.get("/api/v1/communications/notifications/unread-count/").data["unread"] == 1
    client.post("/api/v1/communications/notifications/mark-read/", {}, format="json")
    assert client.get("/api/v1/communications/notifications/unread-count/").data["unread"] == 0


def test_teacher_notice_reaches_only_own_batch(school):
    client = APIClient()
    client.force_authenticate(user=school["teacher"])
    with mock.patch("apps.communications.push.send_push_task.delay"):
        resp = client.post(
            "/api/v1/communications/notices/", {"title": "Costume day", "body": "Bring bells"}, format="json"
        )
    assert resp.status_code == 201
    recipients = set(AppNotification.objects.filter(title="Costume day").values_list("user__username", flat=True))
    assert recipients == {"m_stu", "m_guard"}


def test_student_cannot_send_notice(school):
    client = APIClient()
    client.force_authenticate(user=school["student"])
    resp = client.post("/api/v1/communications/notices/", {"title": "x", "body": "y"}, format="json")
    assert resp.status_code == 403


def test_resources_scoped_to_enrolment(school):
    Resource.objects.create(title="Shared syllabus", url="https://example.com/a")
    Resource.objects.create(title="Kuchipudi audio", url="https://example.com/b", course=school["course"])
    Resource.objects.create(title="Vocal notes", url="https://example.com/c", course=school["other_course"])
    Resource.objects.create(title="Draft", url="https://example.com/d", is_published=False)

    client = APIClient()
    client.force_authenticate(user=school["student"])
    titles = {r["title"] for r in client.get("/api/v1/content/resources/").data["results"]}
    assert titles == {"Shared syllabus", "Kuchipudi audio"}

    client.force_authenticate(user=school["teacher"])
    assert client.get("/api/v1/content/resources/").data["count"] == 3


def test_mobile_attendance_records_and_today(school):
    now = timezone.now()
    session = ClassSession.objects.create(
        batch=school["batch"], starts_at=now, ends_at=now + timedelta(hours=1), mode="OFFLINE"
    )
    student = StudentProfile.objects.get(user=school["student"])
    Attendance.objects.create(session=session, student=student, status=Attendance.Status.PRESENT)

    client = APIClient()
    client.force_authenticate(user=school["student"])
    month = timezone.localdate(now).strftime("%Y-%m")
    records = client.get(f"/api/v1/mobile/attendance/records/?month={month}").data["records"]
    assert [r["status"] for r in records] == ["PRESENT"]

    outsider = StudentProfile.objects.get(user=school["outsider"])
    resp = client.get(f"/api/v1/mobile/attendance/records/?student_id={outsider.id}")
    assert resp.status_code == 404

    client.force_authenticate(user=school["teacher"])
    today = client.get("/api/v1/mobile/sessions/today/").data
    assert len(today) == 1 and today[0]["enrolled"] == 1 and today[0]["marked"] == 1

    assert client.get("/api/v1/mobile/branches/summary/").status_code == 403


def test_leave_request_limited_to_own_students(school):
    student = StudentProfile.objects.get(user=school["student"])
    outsider = StudentProfile.objects.get(user=school["outsider"])
    client = APIClient()
    client.force_authenticate(user=school["student"])
    body = {"from_date": "2026-12-10", "to_date": "2026-12-11", "reason": "Exam"}
    assert client.post("/api/v1/attendance/leaves/", {**body, "student": str(student.id)}).status_code == 201
    assert client.post("/api/v1/attendance/leaves/", {**body, "student": str(outsider.id)}).status_code == 403
