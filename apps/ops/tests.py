import pytest
from rest_framework.test import APIClient

from apps.academics.models import Branch
from apps.accounts.models import GuardianProfile, User


@pytest.mark.django_db
def test_ops_dashboard_admin_only():
    admin = User.objects.create_user(
        username="ops_admin",
        email="ops_admin@example.com",
        password="pass",
        role=User.Role.ADMIN,
    )
    client = APIClient()
    assert client.get("/api/v1/ops/dashboard/").status_code in (401, 403)

    client.force_authenticate(user=admin)
    resp = client.get("/api/v1/ops/dashboard/")
    assert resp.status_code == 200
    assert "students" in resp.data


@pytest.mark.django_db
def test_lms_lesson_list_authenticated():
    user = User.objects.create_user(
        username="ops_student",
        email="ops_student@example.com",
        password="pass",
        role=User.Role.STUDENT,
    )
    client = APIClient()
    client.force_authenticate(user=user)
    resp = client.get("/api/v1/lms/lessons/")
    assert resp.status_code == 200


@pytest.mark.django_db
def test_admin_enroll_student_with_login_and_overview():
    admin = User.objects.create_user(
        username="enroll_admin",
        email="enroll_admin@example.com",
        password="pass",
        role=User.Role.ADMIN,
    )
    g_user = User.objects.create_user(
        username="guard1",
        email="guard1@example.com",
        password="pass",
        role=User.Role.GUARDIAN,
    )
    guardian = GuardianProfile.objects.create(user=g_user)
    branch = Branch.objects.create(
        name="Main Studio",
        slug="main-studio",
        code="MAIN",
        address="12 Temple Road",
        phone="+919999999999",
    )

    client = APIClient()
    client.force_authenticate(user=admin)
    create = client.post(
        "/api/v1/ops/students/",
        {
            "full_name": "Ananya Rao",
            "guardian": str(guardian.id),
            "branch": str(branch.id),
            "status": "ACTIVE",
            "create_username": "ananya.rao",
            "password": "Dance123!",
        },
        format="json",
    )
    assert create.status_code == 201, create.data
    student_id = create.data["id"]
    assert create.data["username"] == "ananya.rao"

    overview = client.get(f"/api/v1/ops/students/{student_id}/overview/")
    assert overview.status_code == 200
    assert overview.data["student"]["full_name"] == "Ananya Rao"
    assert "attendance_summary" in overview.data
    assert "engagement" in overview.data

    pw = client.post(
        f"/api/v1/ops/students/{student_id}/set-password/",
        {"password": "NewPass99"},
        format="json",
    )
    assert pw.status_code == 200

    login_user = User.objects.get(username="ananya.rao")
    assert login_user.check_password("NewPass99")
    assert login_user.role == User.Role.STUDENT


@pytest.mark.django_db
def test_teacher_dashboard_and_student_overview_scoped():
    from apps.academics.models import Batch, Course, Enrollment, Level
    from apps.accounts.models import StaffProfile, StudentProfile

    teacher_user = User.objects.create_user(
        username="t_portal",
        email="t_portal@example.com",
        password="pass",
        role=User.Role.STAFF,
        first_name="Riya",
        last_name="Iyer",
    )
    staff = StaffProfile.objects.create(user=teacher_user, is_teacher=True)
    other_user = User.objects.create_user(
        username="t_other",
        email="t_other@example.com",
        password="pass",
        role=User.Role.STAFF,
    )
    other_staff = StaffProfile.objects.create(user=other_user, is_teacher=True)

    branch = Branch.objects.create(
        name="Teacher Studio",
        slug="teacher-studio",
        code="TCH",
        address="1 Dance Lane",
        phone="+919911112222",
    )
    course = Course.objects.create(
        title="Kuchipudi",
        slug="kuchipudi-t",
        description="Teacher portal test course",
        duration="6 months",
    )
    level = Level.objects.create(course=course, name="Beginner", order=1)
    batch = Batch.objects.create(
        course=course,
        level=level,
        branch=branch,
        teacher=staff,
        name="Morning Batch",
        days_of_week=[0, 2],
        start_time="17:00",
        end_time="18:00",
        capacity=12,
        mode="OFFLINE",
    )
    Batch.objects.create(
        course=course,
        level=level,
        branch=branch,
        teacher=other_staff,
        name="Other Batch",
        days_of_week=[1, 3],
        start_time="18:00",
        end_time="19:00",
        capacity=12,
        mode="OFFLINE",
    )

    g_user = User.objects.create_user(
        username="guard_t1",
        email="guard_t1@example.com",
        password="pass",
        role=User.Role.GUARDIAN,
    )
    guardian = GuardianProfile.objects.create(user=g_user)

    s_user = User.objects.create_user(
        username="stu_t1",
        email="stu_t1@example.com",
        password="pass",
        role=User.Role.STUDENT,
    )
    student = StudentProfile.objects.create(
        user=s_user,
        full_name="Student One",
        student_id="PDN-T1",
        branch=branch,
        guardian=guardian,
        status="ACTIVE",
    )
    Enrollment.objects.create(student=student, batch=batch, status="ACTIVE")

    outsider_user = User.objects.create_user(
        username="stu_out",
        email="stu_out@example.com",
        password="pass",
        role=User.Role.STUDENT,
    )
    outsider = StudentProfile.objects.create(
        user=outsider_user,
        full_name="Outsider",
        student_id="PDN-OUT",
        branch=branch,
        guardian=guardian,
        status="ACTIVE",
    )

    client = APIClient()
    client.force_authenticate(user=teacher_user)

    dash = client.get("/api/v1/teacher/dashboard/")
    assert dash.status_code == 200
    assert dash.data["batches"] == 1
    assert dash.data["students"] == 1
    assert dash.data["is_teacher"] is True

    batches = client.get("/api/v1/teacher/batches/")
    assert batches.status_code == 200
    assert len(batches.data) == 1
    assert batches.data[0]["name"] == "Morning Batch"
    assert batches.data[0]["active_students"] == 1

    students = client.get("/api/v1/teacher/students/")
    assert students.status_code == 200
    rows = students.data["results"] if isinstance(students.data, dict) else students.data
    assert len(rows) == 1
    assert rows[0]["full_name"] == "Student One"

    overview = client.get(f"/api/v1/teacher/students/{student.id}/overview/")
    assert overview.status_code == 200
    assert "leaves" in overview.data
    assert "attendance_summary" in overview.data
    assert "engagement" in overview.data

    denied = client.get(f"/api/v1/teacher/students/{outsider.id}/overview/")
    assert denied.status_code == 404
