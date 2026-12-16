import random
from datetime import date, time, timedelta
from io import BytesIO

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from PIL import Image

from apps.academics.models import (
    Batch,
    Branch,
    ClassSession,
    Course,
    Enrollment,
    Faculty,
    FacultyBranch,
    Level,
)
from apps.academics.services import enroll_student, generate_sessions
from apps.accounts.models import GuardianProfile, StaffProfile, StudentProfile, User
from apps.attendance.models import Attendance
from apps.communications.demo_bookings import ensure_demo_booking_templates
from apps.communications.models import AdmissionEnquiry, DemoBooking
from apps.content.models import Event, GalleryCategory, GalleryItem, Testimonial


class Command(BaseCommand):
    help = "Seeds the database with realistic demo data for development."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            self.stdout.write(self.style.ERROR("Refusing to seed data when DEBUG is False."))
            return

        self.stdout.write("Seeding database...")

        with transaction.atomic():
            self._clear_data()
            self._seed_data()

        self.stdout.write(self.style.SUCCESS("Database seeded successfully!"))
        self.stdout.write(self.style.SUCCESS("Demo credentials:"))
        self.stdout.write(self.style.SUCCESS("Admin: admin / admin"))
        self.stdout.write(self.style.SUCCESS("Staff (Teacher): staff / staff"))
        self.stdout.write(self.style.SUCCESS("Guardian: +919000000001 (OTP: 123456 via stub)"))
        self.stdout.write(self.style.SUCCESS("Student: student / student"))

    def _clear_data(self):
        User.objects.exclude(is_superuser=True).delete()
        DemoBooking.objects.all().delete()
        AdmissionEnquiry.objects.all().delete()
        GalleryItem.objects.all().delete()
        GalleryCategory.objects.all().delete()
        Event.all_objects.all().hard_delete()
        Testimonial.objects.all().delete()
        Faculty.all_objects.all().hard_delete()
        Branch.all_objects.all().hard_delete()
        Course.all_objects.all().hard_delete()

    def _tiny_jpeg(self, name: str = "seed.jpg") -> SimpleUploadedFile:
        buf = BytesIO()
        Image.new("RGB", (64, 48), (180, 60, 40)).save(buf, format="JPEG")
        return SimpleUploadedFile(name, buf.getvalue(), content_type="image/jpeg")

    def _seed_data(self):
        # 1. Base entities
        branch_gnt = Branch.objects.create(
            name="Guntur", slug="gnt", code="GNT", address="Guntur Main", phone="+918000000001"
        )
        branch_hyd = Branch.objects.create(
            name="Hyderabad", slug="hyd", code="HYD", address="Hyd Branch", phone="+918000000002"
        )

        c1 = Course.objects.create(
            title="Kuchipudi Core",
            slug="kc",
            duration="1 year",
            description="Core Kuchipudi programme.",
            short_description="Classical Kuchipudi",
            fee_overview="From ₹2,000/month (editorial — not FeePlan)",
            monthly_fee=200000,
            age_group_min=6,
            age_group_max=18,
        )
        c2 = Course.objects.create(
            title="Bharatanatyam Basics",
            slug="bb",
            duration="6 months",
            description="Intro to Bharatanatyam.",
            fee_overview="From ₹1,500/month",
            monthly_fee=150000,
            age_group_min=5,
            age_group_max=14,
        )
        c3 = Course.objects.create(
            title="Carnatic Music",
            slug="cm",
            duration="1 year",
            description="Vocal foundations.",
            fee_overview="Contact us for fees",
        )

        l1 = Level.objects.create(
            course=c1, name="Beginner", order=1, short_description="Adavus and basics"
        )
        Level.objects.create(
            course=c1, name="Intermediate", order=2, short_description="Items and abhinaya"
        )
        l3 = Level.objects.create(course=c2, name="Level 1", order=1, short_description="Foundation")
        l4 = Level.objects.create(course=c3, name="Vocal 1", order=1, short_description="Sarali")

        # 2. Staff (10)
        staff_profiles = []
        for i in range(10):
            u = User.objects.create_user(username=f"teacher{i}", role=User.Role.STAFF)
            u.set_password("staff")
            u.first_name = "Teacher"
            u.last_name = f"{i}"
            u.save()
            sp = StaffProfile.objects.create(user=u, branch=branch_gnt if i < 5 else branch_hyd, is_teacher=True)
            staff_profiles.append(sp)

        # Base roles
        admin = User.objects.create_superuser(username="admin", password="admin", email="admin@example.com", role=User.Role.ADMIN)
        admin.first_name = "System"
        admin.last_name = "Admin"
        admin.save()

        # Override the first staff to be the known 'staff' credential
        staff_profiles[0].user.username = "staff"
        staff_profiles[0].user.set_password("staff")
        staff_profiles[0].user.save()

        # 3. Batches (6)
        batches = []
        for i in range(6):
            b = Batch.objects.create(
                course=c1 if i < 3 else (c2 if i < 5 else c3),
                level=l1 if i < 3 else (l3 if i < 5 else l4),
                branch=branch_gnt if i % 2 == 0 else branch_hyd,
                teacher=staff_profiles[i],
                name=f"Batch {i+1}",
                days_of_week=[1, 3, 5], # Mon, Wed, Fri
                start_time=time(17, 0),
                end_time=time(18, 0),
                capacity=15,
                mode=Batch.Mode.OFFLINE
            )
            batches.append(b)

        # 4. Guardians and Students (30 students)
        students = []
        guardians = []
        for i in range(30):
            if i % 2 == 0:
                phone = f"+9190000000{i:02d}"
                gu = User.objects.create_user(username=f"guard{i}", role=User.Role.GUARDIAN, phone=phone)
                gu.set_password("password") # Normally guardians login via OTP
                gu.save()
                guardian = GuardianProfile.objects.create(user=gu)
                guardians.append(guardian)
            else:
                guardian = guardians[-1] # siblings

            student = StudentProfile.objects.create(
                full_name=f"Student {i}",
                guardian=guardian,
                branch=batches[i % 6].branch,
                student_id=f"PDN-{batches[i % 6].branch.code}-26-{i:04d}",
                date_of_birth=date(2010 + (i % 5), 1, 1)
            )
            students.append(student)

            # Enroll student in a batch
            enroll_student(student, batches[i % 6], admin)

        # Base role for guardian
        guardians[0].user.phone = "+919000000001"
        guardians[0].user.save()

        # Base role for student (student / student)
        stu_user = User.objects.create_user(username="student", role=User.Role.STUDENT)
        stu_user.set_password("student")
        stu_user.save()
        students[0].user = stu_user
        students[0].save()

        # 5. Month of sessions & attendance
        today = timezone.now().date()
        from_date = today - timedelta(days=30)
        to_date = today + timedelta(days=15)

        for batch in batches:
            generate_sessions(batch, from_date, to_date)

            # Add attendance for past sessions
            past_sessions = batch.sessions.filter(starts_at__date__lt=today, status=ClassSession.Status.SCHEDULED)
            past_sessions.update(status=ClassSession.Status.COMPLETED)

            for session in past_sessions:
                enrollments = batch.enrollments.filter(status=Enrollment.Status.ACTIVE)
                for e in enrollments:
                    status = random.choices(
                        [Attendance.Status.PRESENT, Attendance.Status.ABSENT, Attendance.Status.LATE],
                        weights=[80, 10, 10]
                    )[0]
                    Attendance.objects.create(
                        session=session,
                        student=e.student,
                        status=status,
                        source=Attendance.Source.MANUAL,
                        marked_by=batch.teacher.user
                    )

        # 6. Public faculty ↔ branches
        fac = Faculty.objects.create(
            name="Guru Seed",
            role="Senior Instructor",
            bio="Seed faculty bio for development previews.",
            is_active=True,
        )
        FacultyBranch.objects.create(faculty=fac, branch=branch_gnt, is_primary=True)
        FacultyBranch.objects.create(faculty=fac, branch=branch_hyd, is_primary=False)

        # 7. Content: categories, consent-confirmed + unconfirmed gallery, demo booking
        cat = GalleryCategory.objects.create(
            name="Performances", slug="performances", display_order=1, is_active=True
        )
        event = Event.objects.create(
            title="Seed Annual Day",
            slug="seed-annual-day",
            description="Development sample event.",
            start_date=timezone.now() + timedelta(days=30),
            is_published=True,
            contains_minors=False,
            consent_confirmed=False,
            alt_text="",
        )
        GalleryItem.objects.create(
            title="Confirmed stage photo",
            image=self._tiny_jpeg("gallery-ok.jpg"),
            description="Safe to show on public site.",
            category=cat,
            event=event,
            is_published=True,
            contains_minors=True,
            consent_confirmed=True,
            consent_note="Seed: guardian form on file (dev only).",
            consent_confirmed_by=admin,
            consent_confirmed_at=timezone.now(),
            alt_text="Students on stage at annual day",
            display_order=1,
        )
        GalleryItem.objects.create(
            title="Unconfirmed draft photo",
            image=self._tiny_jpeg("gallery-draft.jpg"),
            description="Must not appear on public API.",
            category=cat,
            is_published=False,
            contains_minors=True,
            consent_confirmed=False,
            alt_text="",
            display_order=2,
        )
        Testimonial.objects.create(
            student_name="Internal Child Name",
            display_name="A. S.",
            course_name="Kuchipudi Core",
            text="Wonderful teachers and care.",
            is_published=True,
            contains_minors=True,
            consent_confirmed=True,
            consent_note="Seed guardian-approved display name.",
            consent_confirmed_by=admin,
            consent_confirmed_at=timezone.now(),
            display_order=1,
        )
        Testimonial.objects.create(
            student_name="Unpublished Child",
            display_name="",
            text="Waiting for consent.",
            is_published=False,
            contains_minors=True,
            consent_confirmed=False,
            display_order=2,
        )

        ensure_demo_booking_templates()
        enquiry = AdmissionEnquiry.objects.create(
            student_name="Demo Seed Child",
            parent_name="Demo Parent",
            email="demo.parent@example.com",
            phone="+919811122233",
            course_interest=c1.title,
            consent_given=True,
            consent_text_version=getattr(settings, "PUBLIC_CONSENT_TEXT_VERSION", "consent-2026-11-30"),
            privacy_policy_version=getattr(
                settings, "PUBLIC_PRIVACY_POLICY_VERSION", "privacy-2026-11-30"
            ),
            consent_given_at=timezone.now(),
            consent_ip_hash="seed",
        )
        DemoBooking.objects.create(
            enquiry=enquiry,
            course=c1,
            branch=branch_gnt,
            preferred_date=timezone.localdate() + timedelta(days=14),
            preferred_time_band=DemoBooking.TimeBand.EVENING,
            status=DemoBooking.Status.REQUESTED,
            alternative_note="Seed demo booking (dev only).",
        )
