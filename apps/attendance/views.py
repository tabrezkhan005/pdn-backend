from datetime import timedelta

from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, response, serializers, status, views, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.academics.models import ClassSession, Enrollment
from apps.accounts.models import StudentProfile
from apps.accounts.permissions import IsAdminOrStaff
from apps.accounts.scopes import scope_students
from apps.accounts.services import log_audit_event
from apps.communications.push import record_and_push

from .models import Attendance, LeaveRequest
from .serializers import (
    BulkAttendanceSerializer,
    LeaveRequestSerializer,
    SessionSerializer,
)
from .services import approve_leave, get_attendance_summary, join_session


class JoinSessionRequestSerializer(serializers.Serializer):
    student_id = serializers.UUIDField(required=False)


class MeetingUrlSerializer(serializers.Serializer):
    meeting_url = serializers.URLField()


class AttendanceSummarySerializer(serializers.Serializer):
    present = serializers.IntegerField(required=False)
    absent = serializers.IntegerField(required=False)
    late = serializers.IntegerField(required=False)
    excused = serializers.IntegerField(required=False)
    total = serializers.IntegerField(required=False)


class SessionViewSet(viewsets.ReadOnlyModelViewSet):
    """
    List sessions scoped to user role.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = SessionSerializer

    def get_queryset(self):
        from apps.accounts.scopes import scope_sessions
        qs = scope_sessions(
            ClassSession.objects.select_related("batch").all(),
            self.request.user,
        )
        date = self.request.query_params.get("date")
        if date:
            qs = qs.filter(starts_at__date=date)
        return qs.order_by("starts_at")

    @action(detail=True, methods=['get'])
    def roster(self, request, pk=None):
        session = self.get_object()

        # Get active enrollments for the batch at the time of the session
        # For simplicity, we just check current ACTIVE status, but ideally
        # we check if enrolled_on <= session.date and (ended_on >= session.date or null)
        # Assuming current active enrollments:
        enrollments = Enrollment.objects.filter(batch=session.batch, status=Enrollment.Status.ACTIVE)

        attendances = Attendance.objects.filter(session=session)
        attendance_map = {a.student_id: a for a in attendances}

        roster_data = []
        for en in enrollments:
            student = en.student
            att = attendance_map.get(student.id)
            photo = None
            if student.photo:
                photo = request.build_absolute_uri(student.photo.url)
            roster_data.append({
                "student_id": student.id,
                "student_name": student.full_name,
                "photo": photo,
                "status": att.status if att else None,
                "note": att.note if att else "",
            })

        return response.Response(roster_data)

    @action(detail=True, methods=['post'])
    def bulk_mark(self, request, pk=None):
        user = request.user
        # Role gate first: only batch teacher or ADMIN may mark. Guardians/students never.
        is_admin = getattr(user, "role", None) == "ADMIN"
        is_batch_teacher = (
            getattr(user, "role", None) == "STAFF"
            and hasattr(user, "staff_profile")
        )
        if not is_admin and not is_batch_teacher:
            return response.Response(
                {"detail": "Only the batch teacher or an admin may mark attendance."},
                status=status.HTTP_403_FORBIDDEN,
            )

        session = self.get_object()
        if not is_admin and session.batch.teacher_id != user.staff_profile.id:
            return response.Response(
                {"detail": "Only the batch teacher or an admin may mark attendance."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Edit window: allowed within 48 hours of session end. Admin override ignores this.
        window_end = session.ends_at + timedelta(hours=48)

        if not is_admin and timezone.now() > window_end:
            return response.Response({"detail": "Edit window closed. Contact admin."}, status=status.HTTP_403_FORBIDDEN)

        serializer = BulkAttendanceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        attendances = serializer.validated_data["attendances"]

        from django.db import transaction
        with transaction.atomic():
            for att_data in attendances:
                student_id = att_data["student_id"]
                att_status = att_data["status"]
                note = att_data.get("note", "")

                att, created = Attendance.objects.get_or_create(
                    session=session,
                    student_id=student_id,
                    defaults={
                        'status': att_status,
                        'source': Attendance.Source.ADMIN_OVERRIDE if is_admin and timezone.now() > window_end else Attendance.Source.MANUAL,
                        'marked_by': user,
                        'note': note
                    }
                )

                before = {}
                if not created:
                    before = {"status": att.status, "note": att.note}
                    att.status = att_status
                    att.note = note
                    att.source = Attendance.Source.ADMIN_OVERRIDE if is_admin and timezone.now() > window_end else Attendance.Source.MANUAL
                    att.marked_by = user
                    att.save()

                    if is_admin and timezone.now() > window_end:
                        log_audit_event(
                            actor=user,
                            action="ADMIN_OVERRIDE_ATTENDANCE",
                            target=att,
                            before_state=before,
                            after_state={"status": att.status, "note": att.note}
                        )

                # Trigger notification if marked ABSENT and changed from present/null
                if att_status == Attendance.Status.ABSENT and (created or before.get("status") != Attendance.Status.ABSENT):
                    from apps.accounts.models import StudentProfile
                    from apps.communications.models import Message
                    from apps.communications.services import notify

                    student = StudentProfile.objects.get(id=student_id)
                    guardian = getattr(student, 'guardian', None)
                    if guardian and guardian.user:
                        notify(
                            event_key="attendance_absent",
                            recipient=guardian.user,
                            student=student,
                            variables={
                                "1": student.full_name,
                                "2": session.starts_at.strftime("%b %d, %Y"),
                            },
                            category=Message.Category.REMINDERS,
                            idempotency_key=f"absent_{session.id}_{student_id}"
                        )

        return response.Response({"detail": "Attendance marked successfully."})


class JoinSessionView(views.APIView):
    """
    POST /api/v1/attendance/sessions/{id}/join/
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = JoinSessionRequestSerializer

    @extend_schema(request=JoinSessionRequestSerializer, responses={200: MeetingUrlSerializer})
    def post(self, request, pk=None):
        session = get_object_or_404(ClassSession, pk=pk)
        user = request.user

        from apps.accounts.models import StudentProfile
        from apps.accounts.scopes import scope_students

        student_id = request.data.get("student_id")
        if student_id:
            student = get_object_or_404(scope_students(StudentProfile.objects.all(), user), id=student_id)
        else:
            if user.role == "STUDENT" and hasattr(user, 'student_profile'):
                student = user.student_profile
            else:
                return response.Response({"detail": "student_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            url = join_session(
                session=session,
                student=student,
                ip_address=request.META.get('REMOTE_ADDR'),
                user_agent=request.META.get('HTTP_USER_AGENT', ''),
                actor=user
            )
            return response.Response({"meeting_url": url})
        except ValueError as e:
            return response.Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)


def push_leave_decision(leave: LeaveRequest, *, approved: bool):
    student = leave.student
    title = "Leave approved" if approved else "Leave not approved"
    body = f"The leave request for {student.full_name} was {'approved' if approved else 'declined'}."
    guardian = getattr(student, "guardian", None)
    recipients = {student.user, getattr(guardian, "user", None), leave.requested_by}
    for recipient in recipients - {None}:
        record_and_push(
            recipient, "leave_decision", title, body, student=student,
            data={"leave_id": str(leave.id), "approved": approved},
        )


class LeaveRequestViewSet(viewsets.ModelViewSet):
    """
    Leave requests endpoints.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = LeaveRequestSerializer

    def get_queryset(self):
        from apps.accounts.scopes import scope_leaves
        return scope_leaves(LeaveRequest.objects.select_related("student"), self.request.user)

    def perform_create(self, serializer):
        user = self.request.user
        student = serializer.validated_data["student"]
        if not scope_students(StudentProfile.objects.filter(pk=student.pk), user).exists():
            raise PermissionDenied("You cannot request leave for this student.")
        serializer.save(requested_by=user)

    @action(detail=True, methods=['post'], permission_classes=[IsAdminOrStaff])
    def approve(self, request, pk=None):
        user = request.user
        leave = self.get_object()
        if leave.status != LeaveRequest.Status.PENDING:
            return response.Response({"detail": "Leave request already decided."}, status=status.HTTP_400_BAD_REQUEST)

        approve_leave(leave, user)
        push_leave_decision(leave, approved=True)
        return response.Response({"detail": "Leave request approved."})

    def perform_destroy(self, instance):
        user = self.request.user
        if instance.status != LeaveRequest.Status.PENDING:
            raise ValidationError("Only a pending leave request can be cancelled.")
        if getattr(user, "role", None) not in ("ADMIN", "STAFF") and instance.requested_by_id != user.id:
            raise PermissionDenied("You cannot cancel this leave request.")
        instance.delete()

    @action(detail=True, methods=['post'], permission_classes=[IsAdminOrStaff])
    def reject(self, request, pk=None):
        user = request.user
        leave = self.get_object()
        leave.status = LeaveRequest.Status.REJECTED
        leave.decided_by = user
        leave.decided_at = timezone.now()
        leave.save()
        push_leave_decision(leave, approved=False)
        return response.Response({"detail": "Leave request rejected."})


class AttendanceSummaryView(views.APIView):
    """
    GET /api/v1/attendance/summary/?student_id=xxx
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = AttendanceSummarySerializer

    @extend_schema(responses={200: AttendanceSummarySerializer})
    def get(self, request):
        user = request.user
        student_id = request.query_params.get("student_id")

        from apps.accounts.models import StudentProfile
        from apps.accounts.scopes import scope_students

        if student_id:
            student = get_object_or_404(scope_students(StudentProfile.objects.all(), user), id=student_id)
        else:
            if user.role == "STUDENT" and hasattr(user, 'student_profile'):
                student = user.student_profile
            else:
                return response.Response({"detail": "student_id is required."}, status=status.HTTP_400_BAD_REQUEST)

        summary = get_attendance_summary(student)
        return response.Response(summary)
