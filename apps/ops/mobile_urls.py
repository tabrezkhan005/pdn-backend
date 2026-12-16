from django.urls import path

from .mobile_views import AttendanceRecordsView, BranchSummaryView, ReceiptsView, TodaySessionsView

urlpatterns = [
    path("attendance/records/", AttendanceRecordsView.as_view(), name="mobile-attendance-records"),
    path("receipts/", ReceiptsView.as_view(), name="mobile-receipts"),
    path("sessions/today/", TodaySessionsView.as_view(), name="mobile-sessions-today"),
    path("branches/summary/", BranchSummaryView.as_view(), name="mobile-branch-summary"),
]
