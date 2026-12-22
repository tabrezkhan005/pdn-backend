from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import Batch, Branch, Course, Faculty, Level

BIO_SHORT_MAX = 280

# Locked public field lists — tests assert these exactly so personal data cannot leak.
PUBLIC_BRANCH_FIELDS = (
    "id",
    "name",
    "slug",
    "address",
    "phone",
    "email",
    "map_url",
    "display_order",
    "faculty",
)

PUBLIC_FACULTY_FIELDS = (
    "id",
    "name",
    "role",
    "bio_short",
    "image",
    "display_order",
    "branches",
)

# Detail retrieve only — full bio for faculty pages (D11). List stays without bio.
PUBLIC_FACULTY_DETAIL_FIELDS = PUBLIC_FACULTY_FIELDS + ("bio",)

PUBLIC_COURSE_FIELDS = (
    "id",
    "title",
    "slug",
    "description",
    "short_description",
    "duration",
    "age_group_min",
    "age_group_max",
    "fee_overview",
    "monthly_fee",
    "image",
    "display_order",
    "levels",
    "schedule_overview",
)

PUBLIC_LEVEL_FIELDS = ("name", "order", "short_description")
PUBLIC_FACULTY_ON_BRANCH_FIELDS = ("id", "name", "role", "image", "bio_short")
PUBLIC_BRANCH_ON_FACULTY_FIELDS = ("id", "slug", "name")
PUBLIC_SCHEDULE_KEYS = ("days_of_week", "time_band", "branch", "level", "mode")


def bio_short(text: str, limit: int = BIO_SHORT_MAX) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


class PublicBranchRefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Branch
        fields = list(PUBLIC_BRANCH_ON_FACULTY_FIELDS)


class PublicFacultyOnBranchSerializer(serializers.ModelSerializer):
    bio_short = serializers.SerializerMethodField()

    class Meta:
        model = Faculty
        fields = list(PUBLIC_FACULTY_ON_BRANCH_FIELDS)

    def get_bio_short(self, obj) -> str:
        return bio_short(obj.bio)


class PublicLevelSerializer(serializers.ModelSerializer):
    class Meta:
        model = Level
        fields = list(PUBLIC_LEVEL_FIELDS)


class BranchSerializer(serializers.ModelSerializer):
    faculty = serializers.SerializerMethodField()

    class Meta:
        model = Branch
        fields = list(PUBLIC_BRANCH_FIELDS)

    @extend_schema_field(PublicFacultyOnBranchSerializer(many=True))
    def get_faculty(self, obj):
        # Prefer prefetched active faculty via through-table when available.
        cache = self.context.setdefault("_branch_faculty_cache", {})
        if obj.pk in cache:
            return cache[obj.pk]
        faculty_qs = (
            Faculty.objects.filter(is_active=True, faculty_branches__branch=obj)
            .distinct()
            .order_by("display_order", "name")
        )
        # Use prefetched related if present
        if (
            hasattr(obj, "_prefetched_objects_cache")
            and "faculty_members" in obj._prefetched_objects_cache
        ):
            faculty_qs = [
                f for f in obj.faculty_members.all() if f.is_active
            ]
            faculty_qs = sorted(
                faculty_qs, key=lambda f: (f.display_order, f.name)
            )
        data = PublicFacultyOnBranchSerializer(
            faculty_qs, many=True, context=self.context
        ).data
        cache[obj.pk] = data
        return data


class FacultySerializer(serializers.ModelSerializer):
    bio_short = serializers.SerializerMethodField()
    branches = serializers.SerializerMethodField()

    class Meta:
        model = Faculty
        fields = list(PUBLIC_FACULTY_FIELDS)

    def get_bio_short(self, obj) -> str:
        return bio_short(obj.bio)

    @extend_schema_field(PublicBranchRefSerializer(many=True))
    def get_branches(self, obj):
        cache = self.context.setdefault("_faculty_branches_cache", {})
        if obj.pk in cache:
            return cache[obj.pk]
        if (
            hasattr(obj, "_prefetched_objects_cache")
            and "branches" in obj._prefetched_objects_cache
        ):
            branches = [b for b in obj.branches.all() if b.is_active]
            branches = sorted(branches, key=lambda b: (b.display_order, b.name))
        else:
            branches = obj.branches.filter(is_active=True).order_by(
                "display_order", "name"
            )
        data = PublicBranchRefSerializer(branches, many=True).data
        cache[obj.pk] = data
        return data


class FacultyDetailSerializer(FacultySerializer):
    """List fields plus full bio for retrieve."""

    class Meta(FacultySerializer.Meta):
        fields = list(PUBLIC_FACULTY_DETAIL_FIELDS)


class CourseSerializer(serializers.ModelSerializer):
    levels = PublicLevelSerializer(many=True, read_only=True)
    schedule_overview = serializers.SerializerMethodField()
    monthly_fee = serializers.IntegerField(
        allow_null=True,
        required=False,
        help_text=(
            "DEPRECATED: use fee_overview for public display. "
            "Not linked to FeePlan/billing. Remove after frontend migrates."
        ),
    )

    class Meta:
        model = Course
        fields = list(PUBLIC_COURSE_FIELDS)

    @extend_schema_field(
        {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "days_of_week": {
                        "type": "array",
                        "items": {"type": "integer"},
                    },
                    "time_band": {"type": "string"},
                    "branch": {
                        "type": "object",
                        "properties": {
                            "slug": {"type": "string"},
                            "name": {"type": "string"},
                        },
                    },
                    "level": {
                        "type": "object",
                        "properties": {"name": {"type": "string"}},
                    },
                    "mode": {"type": "string"},
                },
            },
            "description": (
                "Derived from active Batches. No enrollee counts; "
                "no teacher/staff personal details (Batch.teacher is StaffProfile)."
            ),
        }
    )
    def get_schedule_overview(self, obj):
        """
        Non-personal schedule rows from active batches.
        Cached per course id for the request/serializer context cycle.
        """
        cache = self.context.setdefault("_schedule_overview_cache", {})
        if obj.pk in cache:
            return cache[obj.pk]

        if (
            hasattr(obj, "_prefetched_objects_cache")
            and "batches" in obj._prefetched_objects_cache
        ):
            batches = [b for b in obj.batches.all() if b.is_active]
        else:
            batches = list(
                Batch.objects.filter(course=obj, is_active=True)
                .select_related("branch", "level")
                .order_by("branch__display_order", "start_time", "name")
            )

        rows = []
        for batch in batches:
            if not batch.branch_id or not batch.branch.is_active:
                continue
            start = batch.start_time.strftime("%H:%M")
            end = batch.end_time.strftime("%H:%M")
            rows.append(
                {
                    "days_of_week": list(batch.days_of_week or []),
                    "time_band": f"{start}–{end}",
                    "branch": {
                        "slug": batch.branch.slug,
                        "name": batch.branch.name,
                    },
                    "level": {"name": batch.level.name},
                    "mode": batch.mode,
                }
            )
        cache[obj.pk] = rows
        return rows


class CertificateListItemSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    certificate_number = serializers.CharField()
    student_id = serializers.UUIDField()
    student_name = serializers.CharField()
    course_id = serializers.UUIDField()
    course_title = serializers.CharField()
    level_name = serializers.CharField(allow_null=True)
    status = serializers.CharField()
    issue_date = serializers.DateField()
    pdf_url = serializers.URLField(allow_null=True)


class IssueCertificateSerializer(serializers.Serializer):
    student_id = serializers.UUIDField()
    course_id = serializers.UUIDField()
    level_id = serializers.UUIDField(required=False, allow_null=True)


class IssueCertificateResponseSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    certificate_number = serializers.CharField()
    pdf_url = serializers.URLField(allow_null=True)


class PublicCertificateSerializer(serializers.Serializer):
    certificate_type = serializers.CharField(allow_null=True)
    title = serializers.CharField(allow_null=True)
    issue_date = serializers.DateField(allow_null=True)
    school_name = serializers.CharField()
    status = serializers.CharField()
    student_name = serializers.CharField(required=False)
    certificate_number = serializers.CharField(required=False, allow_null=True)


class LegacyCertificateCodeQuerySerializer(serializers.Serializer):
    code = serializers.CharField(required=True)
