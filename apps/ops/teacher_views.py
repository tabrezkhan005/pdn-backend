from datetime import timedelta

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, response, views, viewsets
from rest_framework.decorators import action

from apps.academics.models import Batch, ClassSession, Enrollment
from apps.accounts.models import StudentProfile
from apps.accounts.scopes import scope_batches, scope_sessions, scope_students
from apps.attendance.models import Attendance, LeaveRequest, SessionJoin
from apps.fees.models import Invoice, Payment
from apps.lms.models import LessonProgress, QuizAttempt

from .serializers import (
    AttendanceOpsSerializer,
    BatchOpsSerializer,
    EnrollmentOpsSerializer,
    InvoiceOpsSerializer,
    PaymentOpsSerializer,
    StudentOpsSerializer,
)


class IsStaffUser(permissions.IsAuthenticated):
    def has_permission(self, request, view):
        return bool(
            super().has_permission(request, view)
            and getattr(request.user, "role", None) == "STAFF"
        )


def student_overview_payload(student: StudentProfile, *, include_fees: bool = True, request=None):
    attendances = list(
        Attendance.objects.filter(student=student)
        .select_related("session", "session__batch")
        .order_by("-marked_at")[:80]
    )
    present = sum(1 for a in attendances if a.status in ("PRESENT", "LATE"))
    late = sum(1 for a in attendances if a.status == "LATE")
    absent = sum(1 for a in attendances if a.status == "ABSENT")
    total = len(attendances)
    since = timezone.now() - timedelta(days=30)
    joins_30d = SessionJoin.objects.filter(student=student, joined_at__gte=since).count()
    quiz_attempts = list(
        QuizAttempt.objects.filter(student=student)
        .select_related("quiz", "quiz__course")
        .order_by("-created_at")[:40]
    )
    lessons = list(
        LessonProgress.objects.filter(student=student)
        .select_related("lesson", "lesson__course")
        .order_by("-updated_at")[:40]
    )
    enrollments = list(
        Enrollment.objects.filter(student=student)
        .select_related("batch", "batch__course", "batch__teacher__user")
        .order_by("-enrolled_on")
    )
    leaves = list(
        LeaveRequest.objects.filter(student=student).order_by("-from_date")[:40]
    )
    invoices = list(Invoice.objects.filter(student=student).order_by("-issue_date")[:40])
    payments = list(Payment.objects.filter(student=student).order_by("-created_at")[:40])
    captured_statuses = {"CAPTURED", "PAID", "SUCCESS", "SETTLED"}
    captured = [p for p in payments if getattr(p, "status", "") in captured_statuses]
    paid_paise = sum(p.amount_paise for p in (captured or payments)) if include_fees else 0

    rate = round((present / total) * 100) if total else None
    quizzes_passed = sum(1 for q in quiz_attempts if q.passed)
    lessons_done = sum(1 for lp in lessons if lp.status == "COMPLETED")

    student_data = StudentOpsSerializer(student, context={"request": request} if request is not None else {}).data
    # Teachers should not see medical notes unless they are also admin (never here).
    student_data.pop("medical_notes", None)

    payload = {
        "student": student_data,
        "attendance_summary": {
            "total": total,
            "present": present,
            "late": late,
            "absent": absent,
            "rate_pct": rate,
        },
        "engagement": {
            "attendance_rate_pct": rate,
            "online_joins_30d": joins_30d,
            "quizzes_attempted": len(quiz_attempts),
            "quizzes_passed": quizzes_passed,
            "lessons_completed": lessons_done,
            "attentiveness": (
                "strong"
                if (rate or 0) >= 85 and joins_30d >= 2
                else "steady"
                if (rate or 0) >= 70
                else "needs_attention"
                if rate is not None
                else "unknown"
            ),
        },
        "enrollments": EnrollmentOpsSerializer(enrollments, many=True).data,
        "attendance": AttendanceOpsSerializer(attendances, many=True).data,
        "leaves": [
            {
                "id": str(lv.id),
                "from_date": lv.from_date,
                "to_date": lv.to_date,
                "reason": lv.reason,
                "status": lv.status,
                "decided_at": lv.decided_at,
            }
            for lv in leaves
        ],
        "quiz_attempts": [
            {
                "id": str(q.id),
                "quiz_title": q.quiz.title,
                "course": q.quiz.course.title if q.quiz.course_id else "",
                "score": q.score,
                "passed": q.passed,
                "submitted_at": q.submitted_at,
                "created_at": q.created_at,
            }
            for q in quiz_attempts
        ],
        "lesson_progress": [
            {
                "id": str(lp.id),
                "lesson_title": lp.lesson.title,
                "course": lp.lesson.course.title if lp.lesson.course_id else "",
                "status": lp.status,
                "completed_at": lp.completed_at,
                "updated_at": lp.updated_at,
            }
            for lp in lessons
        ],
    }
    if include_fees:
        payload["payments"] = PaymentOpsSerializer(payments, many=True).data
        payload["invoices"] = InvoiceOpsSerializer(invoices, many=True).data
        payload["totals"] = {
            "paid_paise": paid_paise,
            "open_invoices": sum(
                1 for inv in invoices if inv.status not in ("PAID", "CANCELLED", "VOID")
            ),
        }
    else:
        payload["payments"] = []
        payload["invoices"] = []
        payload["totals"] = {
            "paid_paise": None,
            "open_invoices": sum(
                1 for inv in invoices if inv.status not in ("PAID", "CANCELLED", "VOID")
            ),
        }
    return payload


class TeacherDashboardView(views.APIView):
    permission_classes = [IsStaffUser]

    def get(self, request):
        user = request.user
        batches = scope_batches(Batch.objects.filter(is_active=True), user)
        sessions = scope_sessions(ClassSession.objects.all(), user)
        upcoming = sessions.filter(status="SCHEDULED", starts_at__gte=timezone.now()).count()
        today = timezone.localdate()
        today_sessions = sessions.filter(starts_at__date=today).count()
        students = scope_students(StudentProfile.objects.all(), user).count()
        pending_leaves = (
            LeaveRequest.objects.filter(
                status="PENDING",
                student__enrollments__batch__teacher=user.staff_profile,
            )
            .distinct()
            .count()
            if hasattr(user, "staff_profile")
            else 0
        )
        return response.Response(
            {
                "batches": batches.count(),
                "students": students,
                "sessions_upcoming": upcoming,
                "sessions_today": today_sessions,
                "pending_leaves": pending_leaves,
                "can_record_payments": bool(
                    getattr(getattr(user, "staff_profile", None), "can_record_payments", False)
                ),
                "is_teacher": bool(
                    getattr(getattr(user, "staff_profile", None), "is_teacher", False)
                ),
            }
        )


class TeacherStudentViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsStaffUser]
    serializer_class = StudentOpsSerializer
    search_fields = ["full_name", "student_id"]

    def get_queryset(self):
        return scope_students(
            StudentProfile.objects.select_related("guardian__user", "branch", "user"),
            self.request.user,
        )

    def filter_queryset(self, queryset):
        q = self.request.query_params.get("search")
        if q:
            from django.db.models import Q

            queryset = queryset.filter(
                Q(full_name__icontains=q)
                | Q(student_id__icontains=q)
                | Q(user__username__icontains=q)
            )
        batch = self.request.query_params.get("batch")
        if batch:
            queryset = queryset.filter(enrollments__batch_id=batch).distinct()
        return queryset

    @action(detail=True, methods=["get"])
    def overview(self, request, pk=None):
        student = get_object_or_404(self.get_queryset(), pk=pk)
        include_fees = bool(
            getattr(getattr(request.user, "staff_profile", None), "can_record_payments", False)
        )
        return response.Response(
            student_overview_payload(student, include_fees=include_fees, request=request)
        )


class TeacherBatchViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsStaffUser]
    serializer_class = BatchOpsSerializer

    def get_queryset(self):
        return scope_batches(
            Batch.objects.select_related("course", "branch", "level", "teacher__user").filter(
                is_active=True
            ),
            self.request.user,
        )

    def list(self, request, *args, **kwargs):
        qs = self.get_queryset()
        data = []
        for batch in qs:
            active = batch.enrollments.filter(status="ACTIVE").count()
            row = BatchOpsSerializer(batch).data
            row["active_students"] = active
            data.append(row)
        return response.Response(data)
