from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.academics.models import Course, Faculty, Level
from apps.content.models import Event, Page, Testimonial
from apps.demo.guards import assert_demo_commands_allowed

COURSES = [
    {
        "slug": "kuchipudi-foundation",
        "title": "Kuchipudi Foundation",
        "short_description": "First steps in Kuchipudi — posture, adavus, rhythm, and stage manners.",
        "description": (
            "A joyful, structured introduction for young beginners. Students learn araimandi, "
            "basic adavus, hastas, and talam counting, and perform their first short items "
            "at the school's annual day."
        ),
        "duration": "1 year",
        "monthly_fee": 150000,
        "fee_overview": "₹1,500 / month",
        "age_group_min": 5,
        "age_group_max": 10,
        "levels": [("Prarambham", "Posture and first adavus"), ("Adavu I", "Footwork sets 1–6")],
    },
    {
        "slug": "kuchipudi-intermediate",
        "title": "Kuchipudi Intermediate",
        "short_description": "Complete adavu vocabulary, jathis, and the first abhinaya items.",
        "description": (
            "Builds the full adavu vocabulary and introduces jathis, shlokas, and simple padams. "
            "Students begin exploring bhava and start preparing for graded examinations."
        ),
        "duration": "2 years",
        "monthly_fee": 200000,
        "fee_overview": "₹2,000 / month",
        "age_group_min": 9,
        "age_group_max": 16,
        "levels": [("Adavu II", "Advanced footwork"), ("Abhinaya I", "Shlokas and padams")],
    },
    {
        "slug": "kuchipudi-advanced-repertoire",
        "title": "Advanced Repertoire & Rangapravesam",
        "short_description": "Tarangam, shabdams, and full items leading to a debut performance.",
        "description": (
            "For committed students preparing for rangapravesam. Covers the plate-dance "
            "tarangam, shabdams, varnams, and dance-drama excerpts with live orchestra rehearsals."
        ),
        "duration": "2–3 years",
        "monthly_fee": 300000,
        "fee_overview": "₹3,000 / month",
        "age_group_min": 13,
        "age_group_max": None,
        "levels": [("Repertoire", "Tarangam and shabdams"), ("Rangapravesam", "Debut preparation")],
    },
    {
        "slug": "kuchipudi-adult-beginners",
        "title": "Adult Beginners",
        "short_description": "Evening and weekend batches for adults starting classical dance.",
        "description": (
            "It is never too late. Paced for working adults, this course builds strength, "
            "grace, and confidence through adavus and short expressive pieces."
        ),
        "duration": "1 year",
        "monthly_fee": 180000,
        "fee_overview": "₹1,800 / month",
        "age_group_min": 18,
        "age_group_max": None,
        "levels": [("Adult I", "Foundations for adults")],
    },
    {
        "slug": "kuchipudi-online",
        "title": "Online Kuchipudi",
        "short_description": "Live online classes with recorded sessions for revision.",
        "description": (
            "Small live batches over video with personal correction, plus class recordings "
            "available in the student portal so you can practise between sessions."
        ),
        "duration": "Flexible",
        "monthly_fee": 160000,
        "fee_overview": "₹1,600 / month",
        "age_group_min": 8,
        "age_group_max": None,
        "levels": [("Online I", "Live foundations")],
    },
]

FACULTY = [
    {
        "name": "Guru Perin Devi",
        "role": "Founder & Artistic Director",
        "bio": (
            "A disciple of the Vempati tradition with over twenty-five years on stage, "
            "Guru Perin Devi founded the school to share Kuchipudi with patience and rigour."
        ),
    },
    {
        "name": "Smt. Sravani Rao",
        "role": "Senior Instructor — Abhinaya",
        "bio": "Specialises in abhinaya and padams, and leads the intermediate batches in Guntur.",
    },
    {
        "name": "Sri Karthik Varma",
        "role": "Nattuvanar & Rhythm Coach",
        "bio": "Conducts nattuvangam for performances and trains students in talam and jathis.",
    },
    {
        "name": "Kum. Harini Reddy",
        "role": "Instructor — Foundation & Online",
        "bio": "Teaches the foundation and online batches with a warm, structured approach.",
    },
]

TESTIMONIALS = [
    ("Lakshmi P., parent", "Kuchipudi Foundation",
     "My daughter looks forward to every class. The teachers are patient and the progress is visible in just a few months."),
    ("Ramesh K., parent", "Kuchipudi Intermediate",
     "The portal makes it easy to see attendance and pay fees. Communication from the school is always clear."),
    ("Ananya S., student", "Advanced Repertoire & Rangapravesam",
     "Preparing for my rangapravesam here has been the most meaningful journey — strict, caring, and inspiring."),
    ("Meera V., adult learner", "Adult Beginners",
     "I started at 34 with no experience. The adult batch is welcoming and I finally performed on stage this year."),
    ("Suresh N., parent", "Online Kuchipudi",
     "We live abroad and the online classes with recordings let our son keep learning from India's tradition."),
    ("Divya M., parent", "Kuchipudi Foundation",
     "Discipline, culture, and confidence — exactly what we hoped for when we enrolled our twins."),
]

ABOUT_PAGE = """Perin Devi Natyalayam is a Kuchipudi classical dance school dedicated to teaching the art with lineage, discipline, and joy.

## Our story

Founded by Guru Perin Devi, the school began as a small weekend class and has grown into a family of branches sharing one syllabus and one teaching philosophy.

## How we teach

- Levelled batches so every student progresses at the right pace
- Strong foundations in adavus, talam, and abhinaya before stage work
- Annual performances, graded examinations, and rangapravesam preparation
- A student and guardian portal for attendance, fees, and lessons

## Our promise

Every student — child or adult — is taught with patience and respect for the tradition, so that Kuchipudi becomes a lifelong companion."""


class Command(BaseCommand):
    help = (
        "Idempotent showcase content for the public website (courses, faculty, "
        "testimonials, events, about page). Existing non-showcase courses, faculty, and testimonials "
        "are moved after the showcase rows in display order. Refuses under production settings."
    )

    @transaction.atomic
    def handle(self, *args, **options):
        assert_demo_commands_allowed("seed_public")
        now = timezone.now()

        course_slugs = []
        for order, data in enumerate(COURSES):
            fields = {k: v for k, v in data.items() if k != "levels"}
            course, _ = Course.objects.update_or_create(
                slug=data["slug"], defaults={**fields, "display_order": order, "is_active": True}
            )
            course_slugs.append(course.slug)
            for level_order, (name, short) in enumerate(data["levels"], start=1):
                Level.objects.update_or_create(
                    course=course, name=name,
                    defaults={"order": level_order, "short_description": short},
                )
        Course.objects.exclude(slug__in=course_slugs).filter(display_order__lt=100).update(
            display_order=100
        )

        faculty_names = []
        for order, data in enumerate(FACULTY):
            Faculty.objects.update_or_create(
                name=data["name"], defaults={**data, "display_order": order, "is_active": True}
            )
            faculty_names.append(data["name"])
        Faculty.objects.exclude(name__in=faculty_names).filter(display_order__lt=100).update(
            display_order=100
        )

        for order, (display_name, course_name, text) in enumerate(TESTIMONIALS):
            Testimonial.objects.update_or_create(
                display_name=display_name,
                defaults={
                    "student_name": display_name.split(",")[0],
                    "course_name": course_name,
                    "text": text,
                    "rating": 5,
                    "display_order": order,
                    "contains_minors": False,
                    "is_published": True,
                },
            )
        Testimonial.objects.exclude(
            display_name__in=[name for name, _, _ in TESTIMONIALS]
        ).filter(display_order__lt=100).update(display_order=100)

        events = [
            ("navaratri-utsavam", "Navaratri Nritya Utsavam", 20, "Main auditorium, Guntur",
             "Nine evenings of Kuchipudi performances by students of every level."),
            ("annual-day-2027", "Annual Day 2027", 45, "Venkateswara Vignana Mandiram",
             "Our flagship showcase with group items, solos, and a dance-drama finale."),
            ("summer-workshop", "Summer Intensive Workshop", 120, "All branches",
             "A two-week intensive on abhinaya and nattuvangam with guest gurus."),
            ("rangapravesam-ananya", "Rangapravesam — Kum. Ananya", -30, "Ravindra Bharathi, Hyderabad",
             "The debut solo recital of our senior student Ananya, with live orchestra."),
        ]
        for slug, title, days, location, description in events:
            Event.objects.update_or_create(
                slug=slug,
                defaults={
                    "title": title,
                    "start_date": now + timedelta(days=days),
                    "location": location,
                    "description": description,
                    "is_published": True,
                },
            )

        Page.objects.update_or_create(
            slug="about",
            defaults={"title": "About Perin Devi Natyalayam", "content": ABOUT_PAGE, "is_published": True},
        )

        self.stdout.write(
            self.style.SUCCESS(
                f"Public showcase seeded: {len(COURSES)} courses, {len(FACULTY)} faculty, "
                f"{len(TESTIMONIALS)} testimonials, {len(events)} events, about page."
            )
        )
