"""
Root conftest for pytest-django.

Sets up environment variables before Django loads so tests can run
without a .env file (e.g. in CI).
"""

import os

import django


def pytest_configure():
    """Set test-safe defaults before Django loads settings."""
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.local")
    os.environ.setdefault("DJANGO_SECRET_KEY", "test-secret-key-not-for-production")
    os.environ.setdefault("DATABASE_URL", "postgres://pdn:pdn@localhost:5432/pdn_test")
    os.environ.setdefault("REDIS_URL", "redis://localhost:6379/1")
    os.environ.setdefault("CELERY_BROKER_URL", "redis://localhost:6379/1")
    os.environ.setdefault("CORS_ALLOWED_ORIGINS", "http://localhost:3000")
    os.environ.setdefault("CSRF_TRUSTED_ORIGINS", "http://localhost:3000")
    # Avoid writing consent unpublish CSV into docs/ during test migrations.
    os.environ.setdefault(
        "CONSENT_UNPUBLISH_REPORT_PATH",
        "/tmp/consent_unpublish_stage1_test.csv",
    )
    # Dedicated test HMAC key — must never equal DJANGO_SECRET_KEY.
    os.environ.setdefault(
        "IP_HASH_KEY",
        "test-ip-hash-key-not-for-production-32b",
    )

    django.setup()

# ruff: noqa: E402

from datetime import date, time, timedelta

import pytest
from django.utils import timezone

from apps.academics.models import Batch, Branch, ClassSession, Course, Enrollment, Level
from apps.accounts.models import GuardianProfile, StaffProfile, StudentProfile, User
from apps.attendance.models import LeaveRequest
from apps.fees.models import FeePlan, Invoice, StudentFeeAssignment, TaxConfig


@pytest.fixture
def setup_data():
    branch = Branch.objects.create(name="Test Branch", slug="test", code="TST", address="Test")
    course = Course.objects.create(title="Test Course", slug="test-course", duration="1 year")
    level = Level.objects.create(course=course, name="Beginner")

    user_staff = User.objects.create_user(username="teacher", role=User.Role.STAFF)
    staff = StaffProfile.objects.create(user=user_staff, branch=branch, is_teacher=True)

    user_guardian = User.objects.create_user(username="guardian", role=User.Role.GUARDIAN)
    guardian = GuardianProfile.objects.create(user=user_guardian)

    student = StudentProfile.objects.create(
        full_name="Test Student",
        guardian=guardian,
        branch=branch,
        student_id="PDN-TST-26-0001"
    )

    batch = Batch.objects.create(
        course=course,
        level=level,
        branch=branch,
        teacher=staff,
        name="Test Batch",
        days_of_week=[0, 2],
        start_time=time(17, 0),
        end_time=time(18, 0),
        capacity=1,
        mode=Batch.Mode.OFFLINE
    )

    return {
        "branch": branch,
        "batch": batch,
        "student": student,
        "staff": staff,
        "course": course
    }


@pytest.fixture
def permission_setup(setup_data):
    batch = setup_data["batch"]
    teacher = setup_data["staff"]
    guardian = setup_data["student"].guardian
    student = setup_data["student"]

    Enrollment.objects.create(student=student, batch=batch, status=Enrollment.Status.ACTIVE)

    session = ClassSession.objects.create(
        batch=batch,
        starts_at=timezone.now(),
        ends_at=timezone.now() + timedelta(hours=1),
        mode=ClassSession.Mode.ONLINE,
        meeting_url="http://zoom.us/test1",
    )

    other_teacher_user = User.objects.create_user(username="other_teacher", role=User.Role.STAFF)
    other_teacher = StaffProfile.objects.create(
        user=other_teacher_user, branch=setup_data["branch"], is_teacher=True
    )

    other_batch = Batch.objects.create(
        course=batch.course,
        level=batch.level,
        branch=setup_data["branch"],
        teacher=other_teacher,
        name="Other Batch",
        days_of_week=[1],
        start_time=batch.start_time,
        end_time=batch.end_time,
        capacity=10,
        mode=Batch.Mode.OFFLINE,
    )

    other_guardian_user = User.objects.create_user(username="other_guardian", role=User.Role.GUARDIAN)
    other_guardian = GuardianProfile.objects.create(user=other_guardian_user)

    other_student = StudentProfile.objects.create(
        full_name="Other Student",
        guardian=other_guardian,
        branch=setup_data["branch"],
        student_id="PDN-TST-26-0002",
    )
    Enrollment.objects.create(student=other_student, batch=other_batch, status=Enrollment.Status.ACTIVE)

    other_session = ClassSession.objects.create(
        batch=other_batch,
        starts_at=timezone.now(),
        ends_at=timezone.now() + timedelta(hours=1),
        mode=ClassSession.Mode.ONLINE,
    )

    admin_user = User.objects.create_user(username="admin", role=User.Role.ADMIN)

    leave = LeaveRequest.objects.create(
        student=student,
        session=session,
        from_date=timezone.now().date(),
        to_date=timezone.now().date(),
        reason="Sick",
    )
    other_leave = LeaveRequest.objects.create(
        student=other_student,
        session=other_session,
        from_date=timezone.now().date(),
        to_date=timezone.now().date(),
        reason="Sick",
    )

    return {
        "admin": admin_user,
        "teacher": teacher.user,
        "other_teacher": other_teacher.user,
        "guardian": guardian.user,
        "other_guardian": other_guardian.user,
        "student": student,
        "student_user": student.user,
        "other_student": other_student,
        "session": session,
        "other_session": other_session,
        "leave": leave,
        "other_leave": other_leave,
    }


@pytest.fixture
def with_student_users(permission_setup):
    su = User.objects.create_user(username="student", role=User.Role.STUDENT)
    permission_setup["student"].user = su
    permission_setup["student"].save()

    osu = User.objects.create_user(username="other_student", role=User.Role.STUDENT)
    permission_setup["other_student"].user = osu
    permission_setup["other_student"].save()

    permission_setup["student_user"] = su
    permission_setup["other_student_user"] = osu
    return permission_setup


@pytest.fixture
def fee_setup(setup_data):
    course = setup_data["course"]
    student = setup_data["student"]

    plan = FeePlan.objects.create(
        course=course,
        name="Monthly Fee",
        amount_paise=100000,
        frequency=FeePlan.Frequency.MONTHLY,
        grace_days=5,
        late_fee_type=FeePlan.LateFeeType.FLAT,
        late_fee_value=5000,
        effective_from=date(2026, 1, 1),
    )

    assignment = StudentFeeAssignment.objects.create(
        student=student,
        fee_plan=plan,
        start_date=date(2026, 1, 1),
    )

    TaxConfig.objects.create(name="GST", rate_basis_points=1800, is_active=True)

    return {
        "student": student,
        "plan": plan,
        "assignment": assignment,
        "admin": User.objects.create_user(username="admin_user_2", role=User.Role.ADMIN),
    }


@pytest.fixture
def payment_setup(fee_setup):
    invoice = Invoice.objects.create(
        student=fee_setup["student"],
        guardian=fee_setup["student"].guardian,
        fee_plan=fee_setup["plan"],
        status=Invoice.Status.ISSUED,
        subtotal_paise=100000,
        tax_paise=18000,
        total_paise=118000,
        balance_paise=118000,
    )
    guardian_user = fee_setup["student"].guardian.user
    other_guardian = User.objects.create_user(username="other", role=User.Role.GUARDIAN)
    return {
        "invoice": invoice,
        "student": fee_setup["student"],
        "guardian_user": guardian_user,
        "other_guardian": other_guardian,
        "admin": fee_setup["admin"],
    }
