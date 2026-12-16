from django.db.models import Q
from rest_framework import permissions, viewsets

from apps.academics.models import Enrollment
from apps.accounts.models import StudentProfile
from apps.accounts.scopes import scope_students

from .models import Event, GalleryCategory, GalleryItem, Page, Resource, Testimonial
from .publishing import (
    filter_public_events,
    filter_public_gallery,
    filter_public_testimonials,
)
from .serializers import (
    EventSerializer,
    GalleryCategorySerializer,
    GalleryItemSerializer,
    PageSerializer,
    ResourceSerializer,
    TestimonialSerializer,
)


class PageViewSet(viewsets.ReadOnlyModelViewSet):
    """Public API to list and retrieve published pages."""

    queryset = Page.objects.filter(is_published=True)
    serializer_class = PageSerializer
    permission_classes = [permissions.AllowAny]
    lookup_field = "slug"


class EventViewSet(viewsets.ReadOnlyModelViewSet):
    """Public API to list and retrieve published events (consent-safe)."""

    queryset = Event.objects.none()
    serializer_class = EventSerializer
    permission_classes = [permissions.AllowAny]
    lookup_field = "slug"

    def get_queryset(self):
        return filter_public_events()


class GalleryCategoryViewSet(viewsets.ReadOnlyModelViewSet):
    """Active gallery categories for public filters."""

    serializer_class = GalleryCategorySerializer
    permission_classes = [permissions.AllowAny]
    lookup_field = "slug"
    queryset = GalleryCategory.objects.filter(is_active=True).order_by(
        "display_order", "name"
    )


class GalleryItemViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Public gallery.

    Filters: ?category=<slug>&event=<event-slug>
    Ordering is stable: display_order, -created_at.
    Only original image URL is returned (no server-side variants).
    """

    queryset = GalleryItem.objects.none()
    serializer_class = GalleryItemSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        qs = filter_public_gallery().select_related("category", "event")
        category = self.request.query_params.get("category")
        if category:
            qs = qs.filter(category__slug=category, category__is_active=True)
        event = self.request.query_params.get("event")
        if event:
            qs = qs.filter(event__slug=event)
        return qs


class TestimonialViewSet(viewsets.ReadOnlyModelViewSet):
    """Public testimonials — display_name only; never student_name."""

    queryset = Testimonial.objects.none()
    serializer_class = TestimonialSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        return filter_public_testimonials()


class ResourceViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Study material for the mobile app. Staff see everything; students and guardians
    see items for the courses, levels, and branches their active enrolments cover.
    Guardians may pass ?student=<id> to narrow to one child.
    """

    serializer_class = ResourceSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        qs = Resource.objects.filter(is_published=True).select_related("course", "level", "branch")
        if user.role in ("ADMIN", "STAFF"):
            return qs
        students = scope_students(StudentProfile.objects.all(), user)
        student_id = self.request.query_params.get("student")
        if student_id:
            students = students.filter(id=student_id)
        enrollments = Enrollment.objects.filter(
            student__in=students, status=Enrollment.Status.ACTIVE
        ).select_related("batch")
        courses = {e.batch.course_id for e in enrollments}
        levels = {e.batch.level_id for e in enrollments}
        branches = {e.batch.branch_id for e in enrollments} | set(
            students.values_list("branch_id", flat=True)
        )
        if not courses:
            return qs.none()
        return qs.filter(
            (Q(course__isnull=True) | Q(course_id__in=courses))
            & (Q(level__isnull=True) | Q(level_id__in=levels))
            & (Q(branch__isnull=True) | Q(branch_id__in=branches))
        )
