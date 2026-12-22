from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    AttendanceOpsViewSet,
    AuditLogOpsViewSet,
    BatchOpsViewSet,
    BranchOpsViewSet,
    CourseOpsViewSet,
    DemoBookingOpsViewSet,
    EnquiryOpsViewSet,
    EnrollmentOpsViewSet,
    EventOpsViewSet,
    FeeAssignmentOpsViewSet,
    FeePlanOpsViewSet,
    GalleryOpsViewSet,
    GuardianOpsViewSet,
    InvoiceOpsViewSet,
    LevelOpsViewSet,
    OfflinePaymentView,
    OpsDashboardView,
    PageOpsViewSet,
    PaymentOpsViewSet,
    ReceiptOpsViewSet,
    ResourceOpsViewSet,
    SessionOpsViewSet,
    StaffOpsViewSet,
    StudentOpsViewSet,
    TestimonialOpsViewSet,
)

router = DefaultRouter()
router.register(r"branches", BranchOpsViewSet, basename="ops-branches")
router.register(r"courses", CourseOpsViewSet, basename="ops-courses")
router.register(r"levels", LevelOpsViewSet, basename="ops-levels")
router.register(r"batches", BatchOpsViewSet, basename="ops-batches")
router.register(r"enrollments", EnrollmentOpsViewSet, basename="ops-enrollments")
router.register(r"sessions", SessionOpsViewSet, basename="ops-sessions")
router.register(r"guardians", GuardianOpsViewSet, basename="ops-guardians")
router.register(r"students", StudentOpsViewSet, basename="ops-students")
router.register(r"staff", StaffOpsViewSet, basename="ops-staff")
router.register(r"invoices", InvoiceOpsViewSet, basename="ops-invoices")
router.register(r"payments", PaymentOpsViewSet, basename="ops-payments")
router.register(r"receipts", ReceiptOpsViewSet, basename="ops-receipts")
router.register(r"fee-plans", FeePlanOpsViewSet, basename="ops-fee-plans")
router.register(r"fee-assignments", FeeAssignmentOpsViewSet, basename="ops-fee-assignments")
router.register(r"enquiries", EnquiryOpsViewSet, basename="ops-enquiries")
router.register(r"demo-bookings", DemoBookingOpsViewSet, basename="ops-demo-bookings")
router.register(r"gallery", GalleryOpsViewSet, basename="ops-gallery")
router.register(r"events", EventOpsViewSet, basename="ops-events")
router.register(r"testimonials", TestimonialOpsViewSet, basename="ops-testimonials")
router.register(r"pages", PageOpsViewSet, basename="ops-pages")
router.register(r"resources", ResourceOpsViewSet, basename="ops-resources")
router.register(r"audit-logs", AuditLogOpsViewSet, basename="ops-audit-logs")
router.register(r"attendance", AttendanceOpsViewSet, basename="ops-attendance")

urlpatterns = [
    path("dashboard/", OpsDashboardView.as_view(), name="ops-dashboard"),
    path("offline-payments/", OfflinePaymentView.as_view(), name="ops-offline-payments"),
    path("", include(router.urls)),
]
