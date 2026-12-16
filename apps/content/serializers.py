from rest_framework import serializers

from .models import Event, GalleryCategory, GalleryItem, Page, Resource, Testimonial

PUBLIC_TESTIMONIAL_FIELDS = (
    "id",
    "display_name",
    "course_name",
    "text",
    "video_url",
    "image",
    "rating",
    "display_order",
)

PUBLIC_GALLERY_FIELDS = (
    "id",
    "title",
    "image",
    "description",
    "display_order",
    "category",
    "event",
    "alt_text",
    "credit",
)

PUBLIC_EVENT_FIELDS = (
    "id",
    "title",
    "slug",
    "description",
    "start_date",
    "end_date",
    "location",
    "image",
    "alt_text",
    "credit",
)

PUBLIC_PAGE_FIELDS = ("id", "title", "slug", "content")

PUBLIC_GALLERY_CATEGORY_FIELDS = ("id", "slug", "name", "display_order")

# Fields that must never appear on anonymous public content responses.
PUBLIC_CONTENT_FORBIDDEN_FIELDS = frozenset(
    {
        "student_name",
        "contains_minors",
        "consent_confirmed",
        "consent_note",
        "consent_confirmed_by",
        "consent_confirmed_at",
        "consent_given",
        "consent_ip_hash",
        "guardian",
        "medical_notes",
        "phone",
        "email",
        "parent_name",
        "is_published",
    }
)


class PageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Page
        fields = list(PUBLIC_PAGE_FIELDS)


class GalleryCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = GalleryCategory
        fields = list(PUBLIC_GALLERY_CATEGORY_FIELDS)


class GalleryCategoryNestedSerializer(serializers.ModelSerializer):
    class Meta:
        model = GalleryCategory
        fields = ["slug", "name"]


class EventSerializer(serializers.ModelSerializer):
    class Meta:
        model = Event
        fields = list(PUBLIC_EVENT_FIELDS)


class GalleryItemSerializer(serializers.ModelSerializer):
    category = GalleryCategoryNestedSerializer(read_only=True)
    event = serializers.SlugRelatedField(slug_field="slug", read_only=True)

    class Meta:
        model = GalleryItem
        fields = list(PUBLIC_GALLERY_FIELDS)


class TestimonialSerializer(serializers.ModelSerializer):
    class Meta:
        model = Testimonial
        fields = list(PUBLIC_TESTIMONIAL_FIELDS)


class ResourceSerializer(serializers.ModelSerializer):
    course_title = serializers.CharField(source="course.title", default=None, read_only=True)
    level_name = serializers.CharField(source="level.name", default=None, read_only=True)
    branch_name = serializers.CharField(source="branch.name", default=None, read_only=True)
    link = serializers.SerializerMethodField()

    class Meta:
        model = Resource
        fields = [
            "id", "title", "description", "kind", "link",
            "course_title", "level_name", "branch_name", "created_at",
        ]

    def get_link(self, obj) -> str:
        if obj.file:
            request = self.context.get("request")
            return request.build_absolute_uri(obj.file.url) if request else obj.file.url
        return obj.url
