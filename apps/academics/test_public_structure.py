"""STAGE 3: public faculty↔branch, course levels/schedule, locked field lists."""

from datetime import time

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from apps.academics.models import Batch, Branch, Course, Faculty, FacultyBranch, Level
from apps.academics.serializers import (
    PUBLIC_BRANCH_FIELDS,
    PUBLIC_COURSE_FIELDS,
    PUBLIC_FACULTY_DETAIL_FIELDS,
    PUBLIC_FACULTY_FIELDS,
    PUBLIC_SCHEDULE_KEYS,
    BranchSerializer,
    CourseSerializer,
    FacultyDetailSerializer,
    FacultySerializer,
)
from apps.accounts.models import StaffProfile, User


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def public_structure(db):
    branch_a = Branch.objects.create(
        name="Guntur",
        slug="guntur",
        code="GNT",
        address="Addr A",
        phone="+910000000001",
        is_active=True,
        display_order=1,
    )
    branch_b = Branch.objects.create(
        name="Vijayawada",
        slug="vijayawada",
        code="VJA",
        address="Addr B",
        phone="+910000000002",
        is_active=True,
        display_order=2,
    )
    course = Course.objects.create(
        title="Bharatanatyam",
        slug="bharatanatyam",
        description="Full desc",
        short_description="Short",
        duration="1 year",
        monthly_fee=150000,
        fee_overview="From ₹1,500/month (editorial; not FeePlan)",
        age_group_min=5,
        age_group_max=16,
        is_active=True,
    )
    level = Level.objects.create(
        course=course,
        name="Beginner",
        order=1,
        short_description="Foundations",
    )
    faculty = Faculty.objects.create(
        name="Guru A",
        role="Senior Instructor",
        bio="x" * 400,
        is_active=True,
    )
    FacultyBranch.objects.create(faculty=faculty, branch=branch_a, is_primary=True)
    FacultyBranch.objects.create(faculty=faculty, branch=branch_b, is_primary=False)

    staff_user = User.objects.create_user(username="batch-teacher", role=User.Role.STAFF)
    staff = StaffProfile.objects.create(user=staff_user, branch=branch_a, is_teacher=True)
    Batch.objects.create(
        course=course,
        level=level,
        branch=branch_a,
        teacher=staff,
        name="Mon Wed",
        days_of_week=[0, 2],
        start_time=time(17, 0),
        end_time=time(18, 0),
        capacity=20,
        mode=Batch.Mode.OFFLINE,
        is_active=True,
    )
    return {
        "branch_a": branch_a,
        "branch_b": branch_b,
        "course": course,
        "level": level,
        "faculty": faculty,
        "staff": staff,
    }


@pytest.mark.django_db
def test_public_serializer_field_lists_locked():
    assert BranchSerializer.Meta.fields == list(PUBLIC_BRANCH_FIELDS)
    assert FacultySerializer.Meta.fields == list(PUBLIC_FACULTY_FIELDS)
    assert CourseSerializer.Meta.fields == list(PUBLIC_COURSE_FIELDS)


@pytest.mark.django_db
def test_faculty_exposes_branches_and_bio_short(api, public_structure):
    resp = api.get("/api/v1/academics/faculty/")
    assert resp.status_code == 200
    payload = resp.json()
    results = payload["results"] if "results" in payload else payload
    assert len(results) == 1
    row = results[0]
    assert set(row.keys()) == set(PUBLIC_FACULTY_FIELDS)
    assert "bio" not in row
    assert len(row["bio_short"]) <= 280
    assert row["bio_short"].endswith("…")
    slugs = {b["slug"] for b in row["branches"]}
    assert slugs == {"guntur", "vijayawada"}
    for b in row["branches"]:
        assert set(b.keys()) == {"id", "slug", "name"}


@pytest.mark.django_db
def test_faculty_detail_includes_full_bio(api, public_structure):
    assert FacultyDetailSerializer.Meta.fields == list(PUBLIC_FACULTY_DETAIL_FIELDS)
    assert FacultySerializer.Meta.fields == list(PUBLIC_FACULTY_FIELDS)
    fid = public_structure["faculty"].id
    resp = api.get(f"/api/v1/academics/faculty/{fid}/")
    assert resp.status_code == 200
    row = resp.json()
    assert set(row.keys()) == set(PUBLIC_FACULTY_DETAIL_FIELDS)
    assert row["bio"] == public_structure["faculty"].bio
    assert "bio_short" in row


@pytest.mark.django_db
def test_branch_exposes_faculty_public_fields_only(api, public_structure):
    resp = api.get(reverse("branch-detail", kwargs={"slug": "guntur"}))
    assert resp.status_code == 200
    row = resp.json()
    assert set(row.keys()) == set(PUBLIC_BRANCH_FIELDS)
    assert len(row["faculty"]) == 1
    f = row["faculty"][0]
    assert set(f.keys()) == {"id", "name", "role", "image", "bio_short"}
    assert f["name"] == "Guru A"
    # No staff personal phone/email leakage
    raw = resp.content.decode()
    assert public_structure["staff"].user.username not in raw


@pytest.mark.django_db
def test_course_levels_fee_overview_and_schedule(api, public_structure):
    resp = api.get(reverse("course-detail", kwargs={"slug": "bharatanatyam"}))
    assert resp.status_code == 200
    row = resp.json()
    assert set(row.keys()) == set(PUBLIC_COURSE_FIELDS)
    assert row["fee_overview"].startswith("From ₹")
    assert row["monthly_fee"] == 150000
    assert row["age_group_min"] == 5
    assert row["age_group_max"] == 16
    assert row["levels"] == [
        {"name": "Beginner", "order": 1, "short_description": "Foundations"}
    ]
    assert len(row["schedule_overview"]) == 1
    sched = row["schedule_overview"][0]
    assert set(sched.keys()) == set(PUBLIC_SCHEDULE_KEYS)
    assert sched["time_band"] == "17:00–18:00"
    assert sched["days_of_week"] == [0, 2]
    assert sched["branch"] == {"slug": "guntur", "name": "Guntur"}
    assert sched["level"] == {"name": "Beginner"}
    assert "capacity" not in sched
    assert "teacher" not in sched
    assert "enroll" not in resp.content.decode().lower()


@pytest.mark.django_db
def test_course_list_schedule_query_count_bounded(api, public_structure):
    # Extra courses/batches should not N+1 when prefetched.
    for i in range(3):
        c = Course.objects.create(
            title=f"Course {i}",
            slug=f"course-{i}",
            description="d",
            duration="6 months",
            is_active=True,
        )
        lvl = Level.objects.create(course=c, name="L1", order=0)
        Batch.objects.create(
            course=c,
            level=lvl,
            branch=public_structure["branch_a"],
            teacher=public_structure["staff"],
            name=f"Batch {i}",
            days_of_week=[1],
            start_time=time(10, 0),
            end_time=time(11, 0),
            capacity=10,
            is_active=True,
        )

    with CaptureQueriesContext(connection) as ctx:
        resp = api.get("/api/v1/academics/courses/")
    assert resp.status_code == 200
    # Prefetch keeps this well below per-course batch queries (allow headroom for
    # auth/session/pagination count).
    assert len(ctx.captured_queries) < 20

    # Context cache: serializing the same course twice hits cache.
    course = public_structure["course"]
    qs = Course.objects.filter(pk=course.pk).prefetch_related("levels", "batches")
    obj = qs.get()
    ser = CourseSerializer(obj, context={})
    first = ser.data["schedule_overview"]
    assert "_schedule_overview_cache" in ser.context
    assert ser.context["_schedule_overview_cache"][obj.pk] == first
    # Second access via same serializer context uses cache (same list identity).
    assert ser.get_schedule_overview(obj) is ser.context["_schedule_overview_cache"][obj.pk]
