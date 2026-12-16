from rest_framework import filters, mixins, response, status, views, viewsets
from rest_framework.decorators import action

from apps.academics.models import Batch, Branch, ClassSession, Course, Enrollment, Level
from apps.accounts.models import AuditLog, GuardianProfile, StaffProfile, StudentProfile
from apps.accounts.permissions import IsAdmin
from apps.attendance.models import Attendance
from apps.communications.models import AdmissionEnquiry, DemoBooking
from apps.content.models import Event, GalleryItem, Page, Testimonial
from apps.fees.models import FeePlan, Invoice, Payment, Receipt, StudentFeeAssignment
from apps.fees.services_payments import record_offline_payment

from .serializers import (
    AttendanceOpsSerializer,
    AuditLogOpsSerializer,
    BatchOpsSerializer,
    BranchOpsSerializer,
    CourseOpsSerializer,
    DemoBookingOpsSerializer,
    EnquiryOpsSerializer,
    EnrollmentOpsSerializer,
    EventOpsSerializer,
    FeeAssignmentOpsSerializer,
    FeePlanOpsSerializer,
    GalleryOpsSerializer,
    GuardianOpsSerializer,
    InvoiceOpsSerializer,
    LevelOpsSerializer,
    OfflinePaymentSerializer,
    PageOpsSerializer,
    PaymentOpsSerializer,
    ReceiptOpsSerializer,
    SessionOpsSerializer,
    StaffOpsSerializer,
    StudentOpsSerializer,
    TestimonialOpsSerializer,
)
from .teacher_views import student_overview_payload


class OpsModelViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAdmin]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]


class BranchOpsViewSet(OpsModelViewSet):
    queryset = Branch.objects.all().order_by("name")
    serializer_class = BranchOpsSerializer
    search_fields = ["name", "code", "slug"]


class CourseOpsViewSet(OpsModelViewSet):
    queryset = Course.objects.all().order_by("title")
    serializer_class = CourseOpsSerializer
    search_fields = ["title", "slug"]


class LevelOpsViewSet(OpsModelViewSet):
    queryset = Level.objects.select_related("course").all()
    serializer_class = LevelOpsSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        course = self.request.query_params.get("course")
        return qs.filter(course_id=course) if course else qs


class BatchOpsViewSet(OpsModelViewSet):
    queryset = Batch.objects.select_related(
        "course", "level", "branch", "teacher__user"
    ).all()
    serializer_class = BatchOpsSerializer
    search_fields = ["name"]


class EnrollmentOpsViewSet(OpsModelViewSet):
    queryset = Enrollment.objects.select_related("student", "batch").all()
    serializer_class = EnrollmentOpsSerializer


class SessionOpsViewSet(OpsModelViewSet):
    queryset = ClassSession.objects.select_related("batch").all().order_by("-starts_at")
    serializer_class = SessionOpsSerializer


class GuardianOpsViewSet(OpsModelViewSet):
    queryset = GuardianProfile.objects.select_related("user").all()
    serializer_class = GuardianOpsSerializer
    search_fields = ["user__username", "user__first_name", "user__last_name", "user__phone"]


class StudentOpsViewSet(OpsModelViewSet):
    queryset = StudentProfile.objects.select_related(
        "guardian__user", "branch", "user"
    ).all()
    serializer_class = StudentOpsSerializer
    search_fields = ["full_name", "student_id", "user__username"]

    def get_queryset(self):
        qs = super().get_queryset()
        status_q = self.request.query_params.get("status")
        branch = self.request.query_params.get("branch")
        if status_q:
            qs = qs.filter(status=status_q)
        if branch:
            qs = qs.filter(branch_id=branch)
        return qs

    @action(detail=True, methods=["post"], url_path="set-password")
    def set_password(self, request, pk=None):
        student = self.get_object()
        password = (request.data.get("password") or "").strip()
        if len(password) < 6:
            return response.Response(
                {"password": "Use at least 6 characters"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not student.user_id:
            return response.Response(
                {"detail": "Student has no login account yet"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        student.user.set_password(password)
        student.user.save(update_fields=["password"])
        return response.Response({"ok": True})

    @action(detail=True, methods=["get"])
    def overview(self, request, pk=None):
        student = self.get_object()
        return response.Response(student_overview_payload(student, include_fees=True))


class StaffOpsViewSet(OpsModelViewSet):
    queryset = StaffProfile.objects.select_related("user", "branch").all()
    serializer_class = StaffOpsSerializer
    search_fields = ["user__username", "user__first_name", "user__last_name"]


class InvoiceOpsViewSet(OpsModelViewSet):
    http_method_names = ["get", "head", "options", "patch"]
    queryset = Invoice.objects.select_related("student").all().order_by("-issue_date")
    serializer_class = InvoiceOpsSerializer
    search_fields = ["invoice_number", "student__full_name", "student__student_id"]

    def get_queryset(self):
        qs = super().get_queryset()
        status_q = self.request.query_params.get("status")
        return qs.filter(status=status_q) if status_q else qs


class PaymentOpsViewSet(OpsModelViewSet):
    http_method_names = ["get", "head", "options"]
    queryset = Payment.objects.select_related("student").all().order_by("-created_at")
    serializer_class = PaymentOpsSerializer
    search_fields = ["student__full_name", "razorpay_payment_id", "reference_note"]

    def get_queryset(self):
        qs = super().get_queryset()
        student = self.request.query_params.get("student")
        return qs.filter(student_id=student) if student else qs


class ReceiptOpsViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsAdmin]
    filter_backends = [filters.SearchFilter]
    queryset = Receipt.objects.select_related("payment__student").all().order_by("-created_at")
    serializer_class = ReceiptOpsSerializer
    search_fields = ["receipt_number", "payment__student__full_name"]


class FeePlanOpsViewSet(OpsModelViewSet):
    queryset = FeePlan.objects.all()
    serializer_class = FeePlanOpsSerializer
    search_fields = ["name"]


class FeeAssignmentOpsViewSet(OpsModelViewSet):
    queryset = StudentFeeAssignment.objects.select_related("student", "fee_plan").all()
    serializer_class = FeeAssignmentOpsSerializer


class OfflinePaymentView(views.APIView):
    permission_classes = [IsAdmin]

    def post(self, request):
        ser = OfflinePaymentSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        student = StudentProfile.objects.filter(id=data["student_id"]).first()
        if not student:
            return response.Response({"detail": "Student not found"}, status=404)
        payment = record_offline_payment(
            student=student,
            amount_paise=data["amount_paise"],
            method=data["method"],
            user=request.user,
            reference_note=data.get("reference_note") or "",
        )
        return response.Response(
            PaymentOpsSerializer(payment).data, status=status.HTTP_201_CREATED
        )


class EnquiryOpsViewSet(OpsModelViewSet):
    queryset = AdmissionEnquiry.objects.all().order_by("-created_at")
    serializer_class = EnquiryOpsSerializer
    search_fields = ["parent_name", "student_name", "phone", "email"]

    def get_queryset(self):
        qs = super().get_queryset()
        status_q = self.request.query_params.get("status")
        return qs.filter(status=status_q) if status_q else qs


class DemoBookingOpsViewSet(OpsModelViewSet):
    queryset = DemoBooking.objects.all().order_by("-created_at")
    serializer_class = DemoBookingOpsSerializer


class GalleryOpsViewSet(OpsModelViewSet):
    queryset = GalleryItem.objects.all().order_by("display_order", "-created_at")
    serializer_class = GalleryOpsSerializer


class EventOpsViewSet(OpsModelViewSet):
    queryset = Event.objects.all().order_by("-created_at")
    serializer_class = EventOpsSerializer


class TestimonialOpsViewSet(OpsModelViewSet):
    queryset = Testimonial.objects.all().order_by("display_order")
    serializer_class = TestimonialOpsSerializer


class PageOpsViewSet(OpsModelViewSet):
    queryset = Page.objects.all().order_by("title")
    serializer_class = PageOpsSerializer
    search_fields = ["title", "slug"]


class AuditLogOpsViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsAdmin]
    filter_backends = [filters.SearchFilter]
    queryset = AuditLog.objects.select_related("actor").all()
    serializer_class = AuditLogOpsSerializer
    search_fields = ["action", "actor__username"]


class AttendanceOpsViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsAdmin]
    queryset = Attendance.objects.select_related("student", "session").all().order_by(
        "-marked_at"
    )
    serializer_class = AttendanceOpsSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        student = self.request.query_params.get("student")
        return qs.filter(student_id=student) if student else qs


class OpsDashboardView(views.APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        return response.Response(
            {
                "students": StudentProfile.objects.count(),
                "guardians": GuardianProfile.objects.count(),
                "staff": StaffProfile.objects.count(),
                "batches": Batch.objects.filter(is_active=True).count(),
                "open_invoices": Invoice.objects.exclude(
                    status__in=["PAID", "CANCELLED", "VOID"]
                ).count(),
                "enquiries": AdmissionEnquiry.objects.filter(status="NEW").count(),
                "sessions_upcoming": ClassSession.objects.filter(status="SCHEDULED").count(),
            }
        )

