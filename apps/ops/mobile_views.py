"""Read endpoints shaped for the mobile app screens (calendar, receipts, today, branches)."""

from datetime import date, datetime, time, timedelta

from django.db.models import Count, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, response, views

from apps.academics.models import Branch, ClassSession, Enrollment
from apps.accounts.models import StudentProfile
from apps.accounts.permissions import IsAdmin
from apps.accounts.scopes import scope_sessions, scope_students
from apps.attendance.models import Attendance, LeaveRequest
from apps.fees.models import Invoice, Payment, Receipt

OPEN_INVOICE_STATUSES = [
    Invoice.Status.ISSUED,
    Invoice.Status.PARTIALLY_PAID,
    Invoice.Status.OVERDUE,
]


def _student_for(request) -> StudentProfile:
    """The requested student within the caller's scope; defaults to the first one (self for students)."""
    students = scope_students(StudentProfile.objects.all(), request.user).order_by("full_name")
    student_id = request.query_params.get("student_id")
    if student_id:
        return get_object_or_404(students, id=student_id)
    student = students.first()
    if student is None:
        raise Http404("No student in scope.")
    return student


def _month_bounds(raw: str | None) -> tuple[date, date]:
    today = timezone.localdate()
    try:
        first = datetime.strptime(raw, "%Y-%m").date() if raw else today.replace(day=1)
    except ValueError:
        first = today.replace(day=1)
    nxt = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    return first, nxt


class AttendanceRecordsView(views.APIView):
    """GET ?student_id=&month=YYYY-MM — one row per session in the month, with status if marked."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        student = _student_for(request)
        first, nxt = _month_bounds(request.query_params.get("month"))
        batch_ids = Enrollment.objects.filter(student=student).values_list("batch_id", flat=True)
        sessions = (
            ClassSession.objects.filter(
                batch_id__in=batch_ids, starts_at__date__gte=first, starts_at__date__lt=nxt
            )
            .select_related("batch")
            .order_by("starts_at")
        )
        marks = {
            a.session_id: a.status
            for a in Attendance.objects.filter(student=student, session__in=sessions)
        }
        leaves = LeaveRequest.objects.filter(
            student=student, status=LeaveRequest.Status.APPROVED,
            from_date__lt=nxt, to_date__gte=first,
        )
        leave_days = set()
        for leave in leaves:
            day = max(leave.from_date, first)
            while day <= leave.to_date and day < nxt:
                leave_days.add(day)
                day += timedelta(days=1)

        rows = []
        for s in sessions:
            local_day = timezone.localtime(s.starts_at).date()
            status = marks.get(s.id)
            if s.status == ClassSession.Status.CANCELLED:
                status = "CANCELLED"
            elif status is None and local_day in leave_days:
                status = "LEAVE"
            rows.append({
                "session_id": str(s.id),
                "date": local_day.isoformat(),
                "starts_at": s.starts_at,
                "ends_at": s.ends_at,
                "batch_name": s.batch.name,
                "mode": s.mode,
                "status": status,
            })
        return response.Response({"student_id": str(student.id), "month": first.strftime("%Y-%m"), "records": rows})


class ReceiptsView(views.APIView):
    """GET ?student_id= — receipts with absolute PDF links."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        student = _student_for(request)
        receipts = Receipt.objects.filter(student=student).select_related("payment").order_by("-created_at")
        return response.Response([
            {
                "id": str(r.id),
                "receipt_number": r.receipt_number,
                "amount_paise": r.amount_paise,
                "method": r.payment.method,
                "paid_at": r.payment.captured_at or r.created_at,
                "pdf_url": request.build_absolute_uri(r.pdf_file.url) if r.pdf_file else None,
            }
            for r in receipts
        ])


class TodaySessionsView(views.APIView):
    """GET — today's sessions in the caller's scope, with how many students are already marked."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        raw = request.query_params.get("date")
        try:
            today = datetime.strptime(raw, "%Y-%m-%d").date() if raw else timezone.localdate()
        except ValueError:
            today = timezone.localdate()
        start = timezone.make_aware(datetime.combine(today, time.min))
        sessions = (
            scope_sessions(ClassSession.objects.all(), request.user)
            .filter(starts_at__gte=start, starts_at__lt=start + timedelta(days=1))
            .select_related("batch__branch", "batch__course")
            .annotate(marked=Count("attendances", distinct=True))
            .order_by("starts_at")
        )
        rows = []
        for s in sessions:
            enrolled = Enrollment.objects.filter(batch=s.batch, status=Enrollment.Status.ACTIVE).count()
            rows.append({
                "id": str(s.id),
                "batch_id": str(s.batch_id),
                "batch_name": s.batch.name,
                "course_title": s.batch.course.title,
                "branch_name": s.batch.branch.name,
                "starts_at": s.starts_at,
                "ends_at": s.ends_at,
                "mode": s.mode,
                "status": s.status,
                "enrolled": enrolled,
                "marked": s.marked,
            })
        return response.Response(rows)


class BranchSummaryView(views.APIView):
    """GET (admin) — per-branch attendance today, sessions, fees this month, outstanding."""

    permission_classes = [IsAdmin]

    def get(self, request):
        today = timezone.localdate()
        day_start = timezone.make_aware(datetime.combine(today, time.min))
        day_end = day_start + timedelta(days=1)
        month_start = timezone.make_aware(datetime.combine(today.replace(day=1), time.min))
        rows = []
        for branch in Branch.objects.filter(is_active=True).order_by("display_order", "name"):
            sessions_today = ClassSession.objects.filter(
                batch__branch=branch, starts_at__gte=day_start, starts_at__lt=day_end
            )
            marks = Attendance.objects.filter(session__in=sessions_today).aggregate(
                total=Count("id"),
                present=Count("id", filter=Q(status__in=[Attendance.Status.PRESENT, Attendance.Status.LATE])),
            )
            collected = Payment.objects.filter(
                student__branch=branch, status=Payment.Status.CAPTURED, captured_at__gte=month_start
            ).aggregate(v=Sum("amount_paise"))["v"] or 0
            outstanding = Invoice.objects.filter(
                student__branch=branch, status__in=OPEN_INVOICE_STATUSES
            ).aggregate(v=Sum("balance_paise"))["v"] or 0
            rows.append({
                "id": str(branch.id),
                "name": branch.name,
                "phone": branch.phone,
                "students": StudentProfile.objects.filter(branch=branch, status="ACTIVE").count(),
                "sessions_today": sessions_today.count(),
                "sessions_cancelled": sessions_today.filter(status=ClassSession.Status.CANCELLED).count(),
                "attendance_marked": marks["total"],
                "attendance_present": marks["present"],
                "collected_month_paise": collected,
                "outstanding_paise": outstanding,
                "defaulters": Invoice.objects.filter(
                    student__branch=branch, status=Invoice.Status.OVERDUE
                ).values("student").distinct().count(),
            })
        return response.Response(rows)
