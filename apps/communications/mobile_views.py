"""Mobile app endpoints: push device registration, notification inbox, staff notices."""

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.academics.models import Batch, Enrollment
from apps.accounts.models import StudentProfile, User
from apps.accounts.scopes import scope_batches

from .models import AppNotification, Device
from .push import record_and_push


class DeviceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Device
        fields = ["token", "platform"]


class AppNotificationSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.full_name", default=None, read_only=True)

    class Meta:
        model = AppNotification
        fields = ["id", "event_key", "title", "body", "data", "student_name", "read_at", "created_at"]


class NoticeSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    body = serializers.CharField(max_length=2000)
    branch = serializers.UUIDField(required=False, allow_null=True)
    batch = serializers.UUIDField(required=False, allow_null=True)


class DeviceView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(request=DeviceSerializer, responses={201: DeviceSerializer})
    def post(self, request):
        serializer = DeviceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        Device.objects.update_or_create(
            token=serializer.validated_data["token"],
            defaults={"user": request.user, "platform": serializer.validated_data["platform"]},
        )
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @extend_schema(request=DeviceSerializer, responses={204: None})
    def delete(self, request):
        Device.objects.filter(user=request.user, token=request.data.get("token", "")).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class AppNotificationViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = AppNotificationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return AppNotification.objects.filter(user=self.request.user).select_related("student")

    @action(detail=False, methods=["get"], url_path="unread-count")
    def unread_count(self, request):
        return Response({"unread": self.get_queryset().filter(read_at__isnull=True).count()})

    @action(detail=False, methods=["post"], url_path="mark-read")
    def mark_read(self, request):
        ids = request.data.get("ids")
        qs = self.get_queryset().filter(read_at__isnull=True)
        if ids:
            qs = qs.filter(id__in=ids)
        updated = qs.update(read_at=timezone.now())
        return Response({"updated": updated})


def notice_recipients(sender: User, branch_id=None, batch_id=None) -> list[tuple[User, StudentProfile]]:
    """Students and their guardians in the sender's scope, narrowed by branch or batch."""
    batches = scope_batches(Batch.objects.filter(is_active=True), sender)
    if batch_id:
        batches = batches.filter(id=batch_id)
    if branch_id:
        batches = batches.filter(branch_id=branch_id)
    students = (
        StudentProfile.objects.filter(
            enrollments__batch__in=batches, enrollments__status=Enrollment.Status.ACTIVE
        )
        .select_related("user", "guardian__user")
        .distinct()
    )
    pairs: list[tuple[User, StudentProfile]] = []
    for student in students:
        if student.user_id:
            pairs.append((student.user, student))
        guardian = getattr(student, "guardian", None)
        if guardian and guardian.user_id:
            pairs.append((guardian.user, student))
    return pairs


class NoticeView(APIView):
    """Free in-app + push notice. Teachers reach only their own batches."""

    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(request=NoticeSerializer, responses={201: None})
    def post(self, request):
        if request.user.role not in (User.Role.ADMIN, User.Role.STAFF):
            return Response({"detail": "Only staff can send notices."}, status=status.HTTP_403_FORBIDDEN)
        serializer = NoticeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        recipients = notice_recipients(request.user, data.get("branch"), data.get("batch"))
        seen: set = set()
        for user, student in recipients:
            if user.id in seen:
                continue
            seen.add(user.id)
            record_and_push(
                user, "notice", data["title"], data["body"], student=student,
                data={"sender": request.user.get_full_name() or request.user.username},
            )
        return Response({"recipients": len(seen)}, status=status.HTTP_201_CREATED)
