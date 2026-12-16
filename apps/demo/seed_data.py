"""
Idempotent demo dataset for staging / local DEBUG.

All rows are wipeable via demo slugs, student_id `-D-` marker, usernames
`demo_*`, or phones under DEMO_PHONE_PREFIX.
"""

from __future__ import annotations

import random
from datetime import date, time, timedelta
from io import BytesIO

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone
from PIL import Image

from apps.academics.models import (
    Batch,
    Branch,
    Certificate,
    ClassSession,
    Course,
    Enrollment,
    Faculty,
    FacultyBranch,
    Level,
)
from apps.academics.services import enroll_student, generate_sessions
from apps.academics.services_certificates import issue_certificate, revoke_certificate
from apps.accounts.models import GuardianProfile, StaffProfile, StudentProfile, User
from apps.attendance.models import Attendance
from apps.communications.demo_bookings import ensure_demo_booking_templates
from apps.communications.models import AdmissionEnquiry, DemoBooking
from apps.content.models import Event, GalleryCategory, GalleryItem, Testimonial
from apps.demo.constants import (
    DEMO_ADMIN_PASSWORD,
    DEMO_ADMIN_PHONE,
    DEMO_ADMIN_USERNAME,
    DEMO_BRANCH_SLUGS,
    DEMO_COURSE_SLUGS,
    DEMO_EVENT_SLUG,
    DEMO_GALLERY_CATEGORY_SLUG,
    DEMO_GUARDIAN_PASSWORD,
    DEMO_GUARDIAN_PHONE,
    DEMO_GUARDIAN_USERNAME,
    DEMO_MARKER,
    DEMO_PHONE_PREFIX,
    DEMO_STUDENT_PASSWORD,
    DEMO_STUDENT_PHONE,
    DEMO_STUDENT_USERNAME,
    DEMO_TEACHER_PASSWORD,
    DEMO_TEACHER_PHONE,
    DEMO_TEACHER_USERNAME,
)
from apps.demo.models import DemoOutboxEntry
from apps.fees.models import (
    Allocation,
    FeePlan,
    Invoice,
    Payment,
    Receipt,
    StudentFeeAssignment,
)

FICTIONAL_FIRST = [
    "Ananya", "Diya", "Ishaan", "Kabir", "Meera", "Neel", "Priya", "Reyansh",
    "Saanvi", "Vihaan", "Aarav", "Myra", "Advait", "Kiara", "Arjun",
]
FICTIONAL_LAST = [
    "Sharma", "Reddy", "Nair", "Iyer", "Patel", "Khan", "Das", "Menon",
]


def _tiny_jpeg(name: str = "demo.jpg", color=(180, 60, 40)) -> SimpleUploadedFile:
    buf = BytesIO()
    Image.new("RGB", (320, 240), color).save(buf, format="JPEG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/jpeg")


def _ensure_user(
    *,
    username: str,
    role: str,
    password: str | None = None,
    phone: str | None = None,
    first_name: str = "",
    last_name: str = "",
    email: str = "",
    is_superuser: bool = False,
) -> User:
    defaults = {
        "role": role,
        "first_name": first_name,
        "last_name": last_name,
        "email": email or f"{username}@demo.pdn.test",
    }
    user, _created = User.objects.get_or_create(username=username, defaults=defaults)
    changed: list[str] = []
    if user.role != role:
        user.role = role
        changed.append("role")
    if phone is not None and user.phone != phone:
        # Clear any other user holding this phone (demo re-seed safety).
        User.objects.filter(phone=phone).exclude(pk=user.pk).update(phone=None)
        user.phone = phone
        changed.append("phone")
    if first_name and user.first_name != first_name:
        user.first_name = first_name
        changed.append("first_name")
    if last_name and user.last_name != last_name:
        user.last_name = last_name
        changed.append("last_name")
    if changed:
        user.save(update_fields=changed)
    if is_superuser and (not user.is_superuser or not user.is_staff):
        user.is_superuser = True
        user.is_staff = True
        user.save(update_fields=["is_superuser", "is_staff"])
    if password:
        user.set_password(password)
        user.save(update_fields=["password"])
    return user


def wipe_demo_data() -> dict[str, int]:
    """Hard-delete only demo-tagged rows. Safe to call when none exist."""
    counts: dict[str, int] = {}

    demo_students = list(StudentProfile.all_objects.filter(student_id__contains="-D-"))
    demo_student_ids = [s.id for s in demo_students]

    receipts = list(Receipt.objects.filter(student_id__in=demo_student_ids))
    counts["receipts"] = len(receipts)
    for r in receipts:
        if r.pdf_file:
            r.pdf_file.delete(save=False)
        r.delete()

    payments = Payment.objects.filter(student_id__in=demo_student_ids)
    Allocation.objects.filter(payment__in=payments).delete()
    counts["payments"] = payments.count()
    payments.delete()

    invoices = Invoice.all_objects.filter(student_id__in=demo_student_ids)
    counts["invoices"] = invoices.count()
    invoices.hard_delete()

    StudentFeeAssignment.all_objects.filter(student_id__in=demo_student_ids).hard_delete()

    certs = list(Certificate.objects.filter(student_id__in=demo_student_ids))
    counts["certificates"] = len(certs)
    for c in certs:
        if c.pdf_file:
            c.pdf_file.delete(save=False)
        c.delete()

    Attendance.objects.filter(student_id__in=demo_student_ids).delete()

    demo_branches = list(Branch.all_objects.filter(slug__in=DEMO_BRANCH_SLUGS))
    demo_courses = list(Course.all_objects.filter(slug__in=DEMO_COURSE_SLUGS))
    # all_objects: soft-deleted batches still PROTECT Level/Course FKs.
    demo_batches = list(
        Batch.all_objects.filter(branch__in=demo_branches)
        | Batch.all_objects.filter(course__in=demo_courses)
        | Batch.all_objects.filter(name__startswith="Demo Batch")
    )
    ClassSession.objects.filter(batch__in=demo_batches).delete()
    Enrollment.objects.filter(batch__in=demo_batches).delete()
    Enrollment.objects.filter(student_id__in=demo_student_ids).delete()
    counts["batches"] = len(demo_batches)
    for b in demo_batches:
        b.hard_delete()

    for s in demo_students:
        s.hard_delete()
    counts["students"] = len(demo_students)

    GalleryItem.objects.filter(event__slug=DEMO_EVENT_SLUG).delete()
    GalleryItem.objects.filter(consent_note__contains=DEMO_MARKER).delete()
    Event.all_objects.filter(slug=DEMO_EVENT_SLUG).hard_delete()
    GalleryCategory.objects.filter(slug=DEMO_GALLERY_CATEGORY_SLUG).delete()
    Testimonial.objects.filter(consent_note__contains=DEMO_MARKER).delete()
    Testimonial.objects.filter(text__contains=DEMO_MARKER).delete()

    Faculty.all_objects.filter(bio__contains=DEMO_MARKER).hard_delete()

    DemoBooking.objects.filter(alternative_note__contains=DEMO_MARKER).delete()
    AdmissionEnquiry.objects.filter(email__endswith="@demo.pdn.test").delete()
    AdmissionEnquiry.objects.filter(consent_ip_hash=DEMO_MARKER).delete()

    FeePlan.all_objects.filter(name__startswith="[DEMO]").hard_delete()

    for course in demo_courses:
        Level.objects.filter(course=course).delete()
        if course.image:
            course.image.delete(save=False)
        course.hard_delete()
    counts["courses"] = len(demo_courses)

    for branch in demo_branches:
        branch.hard_delete()
    counts["branches"] = len(demo_branches)

    demo_users = User.objects.filter(username__startswith="demo_") | User.objects.filter(
        phone__startswith=DEMO_PHONE_PREFIX
    )
    counts["users"] = demo_users.count()
    demo_users.delete()

    DemoOutboxEntry.objects.all().delete()
    return counts


def _ensure_enrollment(student, batch, actor) -> Enrollment:
    existing = Enrollment.objects.filter(
        student=student, batch=batch, status=Enrollment.Status.ACTIVE
    ).first()
    if existing:
        return existing
    return enroll_student(student, batch, actor)


def _ensure_invoice(
    *,
    student,
    guardian,
    fee_plan,
    status: str,
    period_start: date,
    period_end: date,
    total_paise: int,
    paid_paise: int,
    due_date: date,
    issue_date: date,
) -> Invoice:
    inv = Invoice.all_objects.filter(
        student=student,
        fee_plan=fee_plan,
        period_start=period_start,
        period_end=period_end,
        is_deleted=False,
    ).first()
    if inv:
        inv.status = status
        inv.total_paise = total_paise
        inv.subtotal_paise = total_paise
        inv.paid_paise = paid_paise
        inv.balance_paise = max(0, total_paise - paid_paise)
        inv.due_date = due_date
        inv.issue_date = issue_date
        inv.guardian = guardian
        inv.save()
        return inv

    inv = Invoice(
        student=student,
        guardian=guardian,
        fee_plan=fee_plan,
        period_start=period_start,
        period_end=period_end,
        status=status,
        subtotal_paise=total_paise,
        total_paise=total_paise,
        paid_paise=paid_paise,
        balance_paise=max(0, total_paise - paid_paise),
        due_date=due_date,
        issue_date=issue_date,
    )
    inv.save()
    return inv


def _ensure_captured_payment_with_receipt(
    *, student, invoice: Invoice, amount_paise: int, admin: User, ref: str
) -> Payment:
    existing = Payment.objects.filter(
        student=student, reference_note=ref, status=Payment.Status.CAPTURED
    ).first()
    if existing:
        return existing

    payment = Payment.objects.create(
        student=student,
        amount_paise=amount_paise,
        method=Payment.Method.UPI_MANUAL,
        status=Payment.Status.CAPTURED,
        captured_at=timezone.now(),
        recorded_by=admin,
        reference_note=ref,
        razorpay_payment_id=f"pay_demo_{ref.replace(' ', '_')[-40:]}",
    )
    Allocation.objects.get_or_create(
        payment=payment,
        invoice=invoice,
        defaults={"amount_paise": amount_paise},
    )
    invoice.refresh_from_db()
    invoice.paid_paise = min(invoice.total_paise, invoice.paid_paise + amount_paise)
    invoice.balance_paise = max(0, invoice.total_paise - invoice.paid_paise)
    if invoice.balance_paise == 0:
        invoice.status = Invoice.Status.PAID
    elif invoice.paid_paise > 0:
        invoice.status = Invoice.Status.PARTIALLY_PAID
    invoice.save(update_fields=["paid_paise", "balance_paise", "status", "updated_at"])

    try:
        from apps.fees.receipts import generate_receipt_pdf

        generate_receipt_pdf(payment)
    except Exception:
        Receipt.objects.get_or_create(
            payment=payment,
            defaults={"student": student, "amount_paise": amount_paise},
        )
    return payment


def seed_demo_data(*, stdout=None, style=None) -> dict:
    """Create or refresh the full demo dataset. Idempotent."""

    def log(msg: str, success: bool = False) -> None:
        if not stdout:
            return
        if success and style:
            stdout.write(style.SUCCESS(msg))
        else:
            stdout.write(msg)

    rng = random.Random(42)
    today = timezone.localdate()

    with transaction.atomic():
        branch_gnt, _ = Branch.objects.get_or_create(
            slug=DEMO_BRANCH_SLUGS[0],
            defaults={
                "name": "Demo Guntur",
                "code": "DGN",
                "address": "12 Fictional Road, Guntur (demo)",
                "phone": f"{DEMO_PHONE_PREFIX}8001",
                "email": "guntur@demo.pdn.test",
                "is_active": True,
                "display_order": 1,
            },
        )
        branch_hyd, _ = Branch.objects.get_or_create(
            slug=DEMO_BRANCH_SLUGS[1],
            defaults={
                "name": "Demo Hyderabad",
                "code": "DHY",
                "address": "45 Sample Lane, Hyderabad (demo)",
                "phone": f"{DEMO_PHONE_PREFIX}8002",
                "email": "hyd@demo.pdn.test",
                "is_active": True,
                "display_order": 2,
            },
        )

        courses_spec = [
            (
                DEMO_COURSE_SLUGS[0],
                "Demo Kuchipudi Core",
                "Classical Kuchipudi programme for the school-owner demo.",
                "Classical Kuchipudi",
                "From ₹2,000/month (editorial)",
                200000,
                6,
                18,
                [("Beginner", 1), ("Intermediate", 2)],
            ),
            (
                DEMO_COURSE_SLUGS[1],
                "Demo Bharatanatyam Basics",
                "Intro to Bharatanatyam for the demo.",
                "Bharatanatyam intro",
                "From ₹1,500/month",
                150000,
                5,
                14,
                [("Level 1", 1)],
            ),
            (
                DEMO_COURSE_SLUGS[2],
                "Demo Carnatic Music",
                "Vocal foundations (demo).",
                "Carnatic vocal",
                "Contact for fees",
                180000,
                7,
                16,
                [("Vocal 1", 1)],
            ),
        ]
        courses: list[Course] = []
        levels_by_course: dict[str, list[Level]] = {}
        for slug, title, desc, short, fee_ov, monthly, amin, amax, level_specs in courses_spec:
            course, _ = Course.objects.get_or_create(
                slug=slug,
                defaults={
                    "title": title,
                    "description": desc,
                    "short_description": short,
                    "duration": "1 year",
                    "fee_overview": fee_ov,
                    "monthly_fee": monthly,
                    "age_group_min": amin,
                    "age_group_max": amax,
                    "is_active": True,
                },
            )
            if not course.image:
                course.image = _tiny_jpeg(f"{slug}.jpg", (120, 80, 40))
                course.save(update_fields=["image"])
            courses.append(course)
            levels_by_course[slug] = []
            for lname, order in level_specs:
                level, _ = Level.objects.get_or_create(
                    course=course,
                    name=lname,
                    defaults={
                        "order": order,
                        "short_description": f"{lname} {DEMO_MARKER}",
                    },
                )
                levels_by_course[slug].append(level)

        admin = _ensure_user(
            username=DEMO_ADMIN_USERNAME,
            role=User.Role.ADMIN,
            password=DEMO_ADMIN_PASSWORD,
            phone=DEMO_ADMIN_PHONE,
            first_name="Demo",
            last_name="Admin",
            email="demo_admin@demo.pdn.test",
            is_superuser=True,
        )

        staff_profiles: list[StaffProfile] = []
        for i in range(8):
            username = DEMO_TEACHER_USERNAME if i == 0 else f"demo_teacher{i}"
            password = DEMO_TEACHER_PASSWORD
            phone = DEMO_TEACHER_PHONE if i == 0 else f"{DEMO_PHONE_PREFIX}1{i:03d}"
            u = _ensure_user(
                username=username,
                role=User.Role.STAFF,
                password=password,
                phone=phone,
                first_name="Demo",
                last_name=f"Teacher{i}",
            )
            sp, _ = StaffProfile.objects.get_or_create(
                user=u,
                defaults={
                    "branch": branch_gnt if i < 4 else branch_hyd,
                    "is_teacher": True,
                    "bio": f"Demo teacher bio {DEMO_MARKER}",
                    "can_record_payments": i == 0,
                },
            )
            staff_profiles.append(sp)

        batch_defs = [
            (0, DEMO_COURSE_SLUGS[0], 0, branch_gnt, time(17, 0), [0, 2, 4]),
            (1, DEMO_COURSE_SLUGS[0], 0, branch_hyd, time(18, 0), [1, 3]),
            (2, DEMO_COURSE_SLUGS[0], 1, branch_gnt, time(16, 0), [0, 2, 4]),
            (3, DEMO_COURSE_SLUGS[1], 0, branch_hyd, time(17, 30), [1, 3, 5]),
            (4, DEMO_COURSE_SLUGS[1], 0, branch_gnt, time(10, 0), [5, 6]),
            (5, DEMO_COURSE_SLUGS[2], 0, branch_hyd, time(19, 0), [0, 3]),
        ]
        batches: list[Batch] = []
        for idx, course_slug, level_idx, branch, start_t, days in batch_defs:
            course = next(c for c in courses if c.slug == course_slug)
            level = levels_by_course[course_slug][
                min(level_idx, len(levels_by_course[course_slug]) - 1)
            ]
            name = f"Demo Batch {idx + 1}"
            end_hour = min(start_t.hour + 1, 23)
            batch, _ = Batch.objects.get_or_create(
                name=name,
                branch=branch,
                course=course,
                defaults={
                    "level": level,
                    "teacher": staff_profiles[idx % len(staff_profiles)],
                    "days_of_week": days,
                    "start_time": start_t,
                    "end_time": time(end_hour, start_t.minute),
                    "capacity": 15,
                    "mode": Batch.Mode.OFFLINE,
                    "start_date": today - timedelta(days=60),
                    "is_active": True,
                },
            )
            batches.append(batch)

        students: list[StudentProfile] = []
        guardians: list[GuardianProfile] = []
        for i in range(30):
            if i % 2 == 0:
                phone = DEMO_GUARDIAN_PHONE if i == 0 else f"{DEMO_PHONE_PREFIX}{i:04d}"
                username = DEMO_GUARDIAN_USERNAME if i == 0 else f"demo_guard{i}"
                gu = _ensure_user(
                    username=username,
                    role=User.Role.GUARDIAN,
                    phone=phone,
                    password=DEMO_GUARDIAN_PASSWORD,
                    first_name=FICTIONAL_FIRST[i % len(FICTIONAL_FIRST)],
                    last_name=FICTIONAL_LAST[i % len(FICTIONAL_LAST)],
                )
                guardian, _ = GuardianProfile.objects.get_or_create(
                    user=gu,
                    defaults={"relationship_note": f"Parent {DEMO_MARKER}"},
                )
                guardians.append(guardian)
            else:
                guardian = guardians[-1]

            branch = batches[i % 6].branch
            sid = f"PDN-{branch.code}-D-{i:04d}"
            full_name = (
                f"{FICTIONAL_FIRST[(i + 3) % len(FICTIONAL_FIRST)]} "
                f"{FICTIONAL_LAST[(i + 5) % len(FICTIONAL_LAST)]}"
            )
            student, created = StudentProfile.objects.get_or_create(
                student_id=sid,
                defaults={
                    "full_name": full_name,
                    "guardian": guardian,
                    "branch": branch,
                    "date_of_birth": date(2010 + (i % 5), 3, 15),
                    "status": StudentProfile.Status.ACTIVE,
                    "joined_on": today - timedelta(days=90),
                    "photo_consent": True,
                },
            )
            if not created and student.guardian_id != guardian.id:
                student.guardian = guardian
                student.save(update_fields=["guardian"])
            students.append(student)
            _ensure_enrollment(student, batches[i % 6], admin)

        stu_user = _ensure_user(
            username=DEMO_STUDENT_USERNAME,
            role=User.Role.STUDENT,
            password=DEMO_STUDENT_PASSWORD,
            first_name=students[0].full_name.split()[0],
            last_name=students[0].full_name.split()[-1],
            phone=DEMO_STUDENT_PHONE,
        )
        if students[0].user_id != stu_user.id:
            students[0].user = stu_user
            students[0].save(update_fields=["user"])

        from_date = today - timedelta(days=30)
        to_date = today + timedelta(days=14)
        for batch in batches:
            generate_sessions(batch, from_date, to_date)
            batch.sessions.filter(
                starts_at__date__lt=today, status=ClassSession.Status.SCHEDULED
            ).update(status=ClassSession.Status.COMPLETED)
            for session in batch.sessions.filter(
                starts_at__date__lt=today, status=ClassSession.Status.COMPLETED
            ):
                for e in batch.enrollments.filter(status=Enrollment.Status.ACTIVE):
                    Attendance.objects.get_or_create(
                        session=session,
                        student=e.student,
                        defaults={
                            "status": rng.choices(
                                [
                                    Attendance.Status.PRESENT,
                                    Attendance.Status.ABSENT,
                                    Attendance.Status.LATE,
                                ],
                                weights=[80, 10, 10],
                            )[0],
                            "source": Attendance.Source.MANUAL,
                            "marked_by": batch.teacher.user,
                        },
                    )

        fee_plans: list[FeePlan] = []
        for course in courses:
            level = levels_by_course[course.slug][0]
            plan, _ = FeePlan.objects.get_or_create(
                course=course,
                level=level,
                name=f"[DEMO] Monthly {course.title}",
                defaults={
                    "amount_paise": course.monthly_fee or 200000,
                    "frequency": FeePlan.Frequency.MONTHLY,
                    "effective_from": today - timedelta(days=120),
                    "is_active": True,
                },
            )
            fee_plans.append(plan)

        for i, student in enumerate(students[:12]):
            plan = fee_plans[i % len(fee_plans)]
            enrollment = Enrollment.objects.filter(
                student=student, status=Enrollment.Status.ACTIVE
            ).first()
            StudentFeeAssignment.objects.get_or_create(
                student=student,
                fee_plan=plan,
                defaults={
                    "enrollment": enrollment,
                    "start_date": today - timedelta(days=60),
                    "status": StudentFeeAssignment.Status.ACTIVE,
                },
            )

        period_start = today.replace(day=1)
        period_end = (period_start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        showcase = [
            (Invoice.Status.PAID, 200000, 200000, today - timedelta(days=5)),
            (Invoice.Status.PARTIALLY_PAID, 200000, 80000, today + timedelta(days=5)),
            (Invoice.Status.ISSUED, 200000, 0, today + timedelta(days=10)),
            (Invoice.Status.OVERDUE, 200000, 0, today - timedelta(days=20)),
        ]
        for idx, (status, total, paid, due) in enumerate(showcase):
            student = students[idx]
            plan = fee_plans[idx % len(fee_plans)]
            # Unique periods so unique constraint holds across statuses
            p_start = period_start - timedelta(days=31 * (idx + 1))
            p_end = period_end - timedelta(days=31 * (idx + 1))
            initial_status = (
                Invoice.Status.ISSUED
                if status in (Invoice.Status.PAID, Invoice.Status.PARTIALLY_PAID)
                else status
            )
            inv = _ensure_invoice(
                student=student,
                guardian=student.guardian,
                fee_plan=plan,
                status=initial_status,
                period_start=p_start,
                period_end=p_end,
                total_paise=total,
                paid_paise=0,
                due_date=due,
                issue_date=due - timedelta(days=10),
            )
            if status == Invoice.Status.PAID:
                _ensure_captured_payment_with_receipt(
                    student=student,
                    invoice=inv,
                    amount_paise=total,
                    admin=admin,
                    ref=f"{DEMO_MARKER} paid-{idx}",
                )
            elif status == Invoice.Status.PARTIALLY_PAID:
                _ensure_captured_payment_with_receipt(
                    student=student,
                    invoice=inv,
                    amount_paise=paid,
                    admin=admin,
                    ref=f"{DEMO_MARKER} partial-{idx}",
                )
            else:
                inv.status = status
                inv.paid_paise = paid
                inv.balance_paise = total - paid
                inv.save(
                    update_fields=["status", "paid_paise", "balance_paise", "updated_at"]
                )

        for student, course, level, revoke in (
            (students[0], courses[0], levels_by_course[courses[0].slug][0], False),
            (students[1], courses[0], levels_by_course[courses[0].slug][0], True),
            (students[2], courses[1], levels_by_course[courses[1].slug][0], False),
        ):
            existing = Certificate.objects.filter(student=student, course=course).first()
            if existing:
                if revoke and existing.status != Certificate.Status.REVOKED:
                    revoke_certificate(
                        existing, reason=f"Issued in error {DEMO_MARKER}", actor=admin
                    )
                continue
            cert = issue_certificate(student.id, course.id, level.id, admin)
            if revoke:
                revoke_certificate(
                    cert, reason=f"Issued in error {DEMO_MARKER}", actor=admin
                )

        for i, (name, role, branch) in enumerate(
            [
                ("Demo Guru Lakshmi", "Senior Instructor", branch_gnt),
                ("Demo Guru Ravi", "Instructor", branch_hyd),
            ]
        ):
            fac, _ = Faculty.objects.get_or_create(
                name=name,
                defaults={
                    "role": role,
                    "bio": f"{name} teaches classical dance. {DEMO_MARKER}",
                    "is_active": True,
                    "display_order": i + 1,
                },
            )
            if not fac.image:
                fac.image = _tiny_jpeg(f"faculty-{i}.jpg", (60, 100, 140))
                fac.save(update_fields=["image"])
            FacultyBranch.objects.get_or_create(
                faculty=fac, branch=branch, defaults={"is_primary": True}
            )

        cat, _ = GalleryCategory.objects.get_or_create(
            slug=DEMO_GALLERY_CATEGORY_SLUG,
            defaults={
                "name": "Demo Performances",
                "display_order": 1,
                "is_active": True,
            },
        )
        event, _ = Event.objects.get_or_create(
            slug=DEMO_EVENT_SLUG,
            defaults={
                "title": "Demo Annual Day",
                "description": f"School-owner demo event. {DEMO_MARKER}",
                "start_date": timezone.now() + timedelta(days=30),
                "location": "Demo Guntur hall",
                "is_published": True,
                "contains_minors": False,
                "consent_confirmed": False,
                "alt_text": "Annual day banner",
            },
        )
        if not event.image:
            event.image = _tiny_jpeg("event.jpg", (40, 40, 80))
            event.save(update_fields=["image"])

        if not GalleryItem.objects.filter(title="Demo confirmed stage photo").exists():
            GalleryItem.objects.create(
                title="Demo confirmed stage photo",
                image=_tiny_jpeg("gallery-ok.jpg", (200, 160, 80)),
                description="Safe to show on public site.",
                category=cat,
                event=event,
                is_published=True,
                contains_minors=True,
                consent_confirmed=True,
                consent_note=f"{DEMO_MARKER} guardian form on file",
                consent_confirmed_by=admin,
                consent_confirmed_at=timezone.now(),
                alt_text="Students on stage at demo annual day",
                display_order=1,
            )
        if not GalleryItem.objects.filter(title="Demo unconfirmed draft photo").exists():
            GalleryItem.objects.create(
                title="Demo unconfirmed draft photo",
                image=_tiny_jpeg("gallery-draft.jpg", (80, 80, 80)),
                description="Must not appear on public API.",
                category=cat,
                is_published=False,
                contains_minors=True,
                consent_confirmed=False,
                consent_note=f"{DEMO_MARKER} awaiting consent",
                alt_text="",
                display_order=2,
            )

        Testimonial.objects.get_or_create(
            student_name="Internal Demo Child",
            defaults={
                "display_name": "A parent",
                "course_name": courses[0].title,
                "text": f"Wonderful teachers and care. {DEMO_MARKER}",
                "is_published": True,
                "contains_minors": True,
                "consent_confirmed": True,
                "consent_note": f"{DEMO_MARKER} approved display name",
                "consent_confirmed_by": admin,
                "consent_confirmed_at": timezone.now(),
                "display_order": 1,
            },
        )
        Testimonial.objects.get_or_create(
            student_name="Unpublished Demo Child",
            defaults={
                "display_name": "",
                "course_name": courses[0].title,
                "text": f"Waiting for consent. {DEMO_MARKER}",
                "is_published": False,
                "contains_minors": True,
                "consent_confirmed": False,
                "consent_note": DEMO_MARKER,
                "display_order": 2,
            },
        )

        ensure_demo_booking_templates()
        enquiry, _ = AdmissionEnquiry.objects.get_or_create(
            email="parent@demo.pdn.test",
            defaults={
                "student_name": "Demo Enquiry Child",
                "parent_name": "Demo Enquiry Parent",
                "phone": f"{DEMO_PHONE_PREFIX}7777",
                "course_interest": courses[0].title,
                "consent_given": True,
                "consent_text_version": getattr(
                    settings, "PUBLIC_CONSENT_TEXT_VERSION", "consent-2026-11-30"
                ),
                "privacy_policy_version": getattr(
                    settings, "PUBLIC_PRIVACY_POLICY_VERSION", "privacy-2026-11-30"
                ),
                "consent_given_at": timezone.now(),
                "consent_ip_hash": DEMO_MARKER,
            },
        )
        DemoBooking.objects.get_or_create(
            enquiry=enquiry,
            course=courses[0],
            defaults={
                "branch": branch_gnt,
                "preferred_date": today + timedelta(days=14),
                "preferred_time_band": DemoBooking.TimeBand.EVENING,
                "status": DemoBooking.Status.REQUESTED,
                "alternative_note": f"Seed demo booking {DEMO_MARKER}",
            },
        )

    summary = {
        "branches": Branch.objects.filter(slug__in=DEMO_BRANCH_SLUGS).count(),
        "courses": Course.objects.filter(slug__in=DEMO_COURSE_SLUGS).count(),
        "batches": Batch.objects.filter(name__startswith="Demo Batch").count(),
        "staff": User.objects.filter(username__startswith="demo_teacher").count(),
        "students": StudentProfile.objects.filter(student_id__contains="-D-").count(),
        "sessions": ClassSession.objects.filter(
            batch__name__startswith="Demo Batch"
        ).count(),
        "invoices": Invoice.objects.filter(student__student_id__contains="-D-").count(),
        "certificates": Certificate.objects.filter(
            student__student_id__contains="-D-"
        ).count(),
    }
    log(f"Demo seed ready: {summary}", success=True)
    return summary
