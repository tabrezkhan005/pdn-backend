import uuid

from django.conf import settings
from django.db.models import Prefetch, Q
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import permissions, status, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import StudentProfile
from apps.accounts.permissions import IsAdmin
from apps.accounts.scopes import scope_students

from .models import Branch, Certificate, Course, Faculty
from .serializers import (
    BranchSerializer,
    CertificateListItemSerializer,
    CourseSerializer,
    FacultyDetailSerializer,
    FacultySerializer,
    IssueCertificateResponseSerializer,
    IssueCertificateSerializer,
    LegacyCertificateCodeQuerySerializer,
    PublicCertificateSerializer,
)


def _public_certificate_payload(cert=None):
    school_name = settings.SCHOOL_NAME
    show_name = settings.CERTIFICATE_PUBLIC_SHOW_STUDENT_NAME
    if cert is None:
        return {
            "certificate_type": None,
            "title": None,
            "issue_date": None,
            "school_name": school_name,
            "status": "INVALID",
            "certificate_number": None,
        }

    if cert.status == Certificate.Status.REVOKED:
        data = {
            "certificate_type": "COURSE",
            "title": cert.course.title,
            "issue_date": cert.issue_date,
            "school_name": school_name,
            "status": "REVOKED",
            "certificate_number": cert.certificate_number,
        }
    else:
        data = {
            "certificate_type": "COURSE",
            "title": cert.course.title,
            "issue_date": cert.issue_date,
            "school_name": school_name,
            "status": "VERIFIED",
            "certificate_number": cert.certificate_number,
        }
        if show_name:
            data["student_name"] = cert.student.full_name
    return data


def _noindex_response(data, status_code=200):
    resp = Response(data, status=status_code)
    resp["X-Robots-Tag"] = "noindex, nofollow"
    return resp


def lookup_certificate(identifier: str):
    """Resolve by primary UUID or verification_token (legacy codes)."""
    qs = Certificate.objects.select_related("course", "student")
    try:
        uid = uuid.UUID(str(identifier))
    except (ValueError, TypeError, AttributeError):
        return qs.filter(verification_token=str(identifier)).first()
    return qs.filter(Q(id=uid) | Q(verification_token=str(identifier))).first()


class BranchViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Public API to list and retrieve active branches.
    """

    queryset = Branch.objects.none()
    serializer_class = BranchSerializer
    permission_classes = [permissions.AllowAny]
    lookup_field = "slug"

    def get_queryset(self):
        return (
            Branch.objects.filter(is_active=True)
            .prefetch_related(
                Prefetch(
                    "faculty_members",
                    queryset=Faculty.objects.filter(is_active=True).order_by(
                        "display_order", "name"
                    ),
                )
            )
            .order_by("display_order", "name")
        )


class CourseViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Public API to list and retrieve active courses.
    """

    queryset = Course.objects.none()
    serializer_class = CourseSerializer
    permission_classes = [permissions.AllowAny]
    lookup_field = "slug"

    def get_queryset(self):
        from .models import Batch, Level

        return (
            Course.objects.filter(is_active=True)
            .prefetch_related(
                Prefetch(
                    "levels",
                    queryset=Level.objects.order_by("order", "name"),
                ),
                Prefetch(
                    "batches",
                    queryset=Batch.objects.filter(is_active=True)
                    .select_related("branch", "level")
                    .order_by("branch__display_order", "start_time", "name"),
                ),
            )
            .order_by("display_order", "title")
        )


class FacultyViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Public API to list and retrieve active faculty members.
    List omits full bio; retrieve includes bio (D11).
    """

    queryset = Faculty.objects.none()
    serializer_class = FacultySerializer
    permission_classes = [permissions.AllowAny]

    def get_serializer_class(self):
        if self.action == "retrieve":
            return FacultyDetailSerializer
        return FacultySerializer

    def get_queryset(self):
        return (
            Faculty.objects.filter(is_active=True)
            .prefetch_related(
                Prefetch(
                    "branches",
                    queryset=Branch.objects.filter(is_active=True).order_by(
                        "display_order", "name"
                    ),
                )
            )
            .order_by("display_order", "name")
        )


class PublicCertificateVerificationView(APIView):
    """
    Public API to verify a certificate by UUID id or verification_token.
    No student name by default; identical envelope for unknown tokens.
    """

    permission_classes = [permissions.AllowAny]
    serializer_class = PublicCertificateSerializer

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="certificate_id",
                type=str,
                location=OpenApiParameter.PATH,
                description="Certificate UUID or verification token",
            )
        ],
        responses=PublicCertificateSerializer,
    )
    def get(self, request, certificate_id):
        cert = lookup_certificate(certificate_id)
        return _noindex_response(_public_certificate_payload(cert))


class LegacyCertificateCodeVerificationView(APIView):
    """
    Temporary alias for GET /api/certificates/verify/?code=TOKEN (one release).
    """

    permission_classes = [permissions.AllowAny]
    serializer_class = PublicCertificateSerializer

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="code",
                type=str,
                location=OpenApiParameter.QUERY,
                required=True,
                description="Legacy verification code / token",
            )
        ],
        responses=PublicCertificateSerializer,
    )
    def get(self, request):
        query = LegacyCertificateCodeQuerySerializer(data=request.query_params)
        if not query.is_valid():
            return _noindex_response(_public_certificate_payload(None))
        cert = lookup_certificate(query.validated_data["code"])
        return _noindex_response(_public_certificate_payload(cert))


class CertificateListView(APIView):
    """GET certificates in the caller's scope. Optional ?student_id=."""

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = CertificateListItemSerializer

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="student_id",
                type=str,
                location=OpenApiParameter.QUERY,
                required=False,
            )
        ],
        responses={200: CertificateListItemSerializer(many=True)},
    )
    def get(self, request):
        students = scope_students(StudentProfile.objects.all(), request.user)
        student_id = request.query_params.get("student_id")
        if student_id:
            students = students.filter(id=student_id)
        certs = (
            Certificate.objects.filter(student__in=students)
            .select_related("student", "course", "level")
            .order_by("-issue_date")
        )
        rows = []
        for cert in certs:
            pdf_url = None
            if cert.pdf_file:
                pdf_url = request.build_absolute_uri(cert.pdf_file.url)
            rows.append(
                {
                    "id": str(cert.id),
                    "certificate_number": cert.certificate_number,
                    "student_id": str(cert.student_id),
                    "student_name": cert.student.full_name,
                    "course_id": str(cert.course_id),
                    "course_title": cert.course.title,
                    "level_name": cert.level.name if cert.level_id else None,
                    "status": cert.status,
                    "issue_date": cert.issue_date,
                    "pdf_url": pdf_url,
                }
            )
        return Response(rows)


class IssueCertificateView(APIView):
    """
    POST /api/v1/academics/certificates/issue/
    Body: {"student_id": "...", "course_id": "...", "level_id": "..."}
    Requires ADMIN role (not Django is_staff).
    """

    permission_classes = [IsAdmin]
    serializer_class = IssueCertificateSerializer

    @extend_schema(
        request=IssueCertificateSerializer,
        responses={201: IssueCertificateResponseSerializer},
    )
    def post(self, request):
        serializer = IssueCertificateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        student_id = serializer.validated_data["student_id"]
        course_id = serializer.validated_data["course_id"]
        level_id = serializer.validated_data.get("level_id")

        try:
            from .services_certificates import issue_certificate

            cert = issue_certificate(student_id, course_id, level_id, issuer=request.user)
            pdf_url = None
            if getattr(cert, "pdf_file", None) and getattr(cert.pdf_file, "url", None):
                pdf_url = request.build_absolute_uri(cert.pdf_file.url)
            return Response(
                {
                    "id": str(cert.id),
                    "certificate_number": str(cert.certificate_number),
                    "pdf_url": pdf_url,
                },
                status=status.HTTP_201_CREATED,
            )
        except Exception as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
