from django.core.signing import BadSignature, Signer
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.academics.models import ClassSession
from apps.accounts.models import StudentProfile
from apps.accounts.permissions import IsAdmin
from apps.accounts.scopes import scope_students
from apps.attendance.services import join_session

from .models import (
    AdmissionEnquiry,
    Broadcast,
    ContactMessage,
    DemoBooking,
    MessageTemplate,
    NotificationPreference,
)
from .serializers import (
    AdmissionEnquirySerializer,
    BroadcastSerializer,
    ContactMessageSerializer,
    DemoBookingCreateSerializer,
    MessageTemplateSerializer,
)
from .services_broadcast import cancel_broadcast, confirm_broadcast, preview_broadcast
from .throttles import ContactRateThrottle, DemoBookingRateThrottle, EnquiryRateThrottle


class AdmissionEnquiryViewSet(mixins.CreateModelMixin, viewsets.GenericViewSet):
    """Public API to submit admission enquiries."""

    queryset = AdmissionEnquiry.objects.all()
    serializer_class = AdmissionEnquirySerializer
    permission_classes = [permissions.AllowAny]
    throttle_classes = [EnquiryRateThrottle]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Honeypot may return an unsaved instance — still respond 201.
        instance = serializer.save()
        if instance.pk is None:
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        headers = self.get_success_headers(serializer.data)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)


class ContactMessageViewSet(mixins.CreateModelMixin, viewsets.GenericViewSet):
    """Public API to submit contact messages."""

    queryset = ContactMessage.objects.all()
    serializer_class = ContactMessageSerializer
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ContactRateThrottle]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        instance = serializer.save()
        if instance.pk is None:
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        headers = self.get_success_headers(serializer.data)
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers=headers)


class DemoBookingViewSet(mixins.CreateModelMixin, viewsets.GenericViewSet):
    """
    Public create-only demo booking. Never lists or retrieves others' bookings.
    Never auto-confirms — status is always REQUESTED on create.
    """

    queryset = DemoBooking.objects.none()
    serializer_class = DemoBookingCreateSerializer
    permission_classes = [permissions.AllowAny]
    throttle_classes = [DemoBookingRateThrottle]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        instance = serializer.save()
        data = serializer.data
        if instance.pk is None:
            return Response(data, status=status.HTTP_201_CREATED)
        headers = self.get_success_headers(data)
        return Response(data, status=status.HTTP_201_CREATED, headers=headers)


class JoinLinkRequestSerializer(serializers.Serializer):
    token = serializers.CharField()


class JoinLinkResponseSerializer(serializers.Serializer):
    meeting_url = serializers.URLField()


class TrackedJoinLinkView(APIView):
    """
    POST /api/v1/communications/join-link/
    Body: {"token": "..."}
    Verifies the token, logs the session join, and returns the meeting URL.
    """

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = JoinLinkRequestSerializer

    @extend_schema(request=JoinLinkRequestSerializer, responses={200: JoinLinkResponseSerializer})
    def post(self, request):
        token = request.data.get("token")
        if not token:
            return Response({"detail": "Token is required."}, status=status.HTTP_400_BAD_REQUEST)

        signer = Signer(salt="class_join_link")
        try:
            payload = signer.unsign(token)
            session_id, student_id = payload.split(":")
        except (BadSignature, ValueError):
            return Response(
                {"detail": "Invalid or expired join token."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = request.user
        student = get_object_or_404(scope_students(StudentProfile.objects.all(), user), id=student_id)
        session = get_object_or_404(ClassSession, id=session_id)

        try:
            url = join_session(
                session=session,
                student=student,
                ip_address=request.META.get("REMOTE_ADDR"),
                user_agent=request.META.get("HTTP_USER_AGENT", ""),
                actor=user,
            )
            return Response({"meeting_url": url})
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)


class MessageTemplateViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Admin list of message templates for broadcast composition."""

    serializer_class = MessageTemplateSerializer
    permission_classes = [IsAdmin]

    def get_queryset(self):
        return MessageTemplate.objects.filter(is_active=True).order_by("key", "channel")


class BroadcastViewSet(viewsets.ModelViewSet):
    """API for managing broadcasts."""

    queryset = Broadcast.objects.all()
    serializer_class = BroadcastSerializer
    permission_classes = [IsAdmin]

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @action(detail=True, methods=["post"])
    def preview(self, request, pk=None):
        try:
            broadcast = preview_broadcast(pk)
            return Response(
                {
                    "status": broadcast.status,
                    "preview_count": broadcast.preview_count,
                    "preview_cost_paise": broadcast.preview_cost_paise,
                }
            )
        except Exception as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        try:
            broadcast = confirm_broadcast(pk)
            return Response({"status": broadcast.status})
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        try:
            broadcast = cancel_broadcast(pk)
            return Response({"status": broadcast.status})
        except Exception as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)


class NotificationPreferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = NotificationPreference
        fields = [
            "whatsapp_transactional",
            "whatsapp_reminders",
            "whatsapp_announcements",
            "whatsapp_marketing",
            "email_transactional",
            "email_reminders",
            "email_announcements",
            "email_marketing",
        ]


class NotificationPreferenceView(APIView):
    """
    GET/PATCH notification preferences for the authenticated guardian.
    """

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = NotificationPreferenceSerializer

    def get_object(self):
        guardian = getattr(self.request.user, "guardian_profile", None)
        if not guardian:
            return None
        pref, _ = NotificationPreference.objects.get_or_create(guardian=guardian)
        return pref

    @extend_schema(responses={200: NotificationPreferenceSerializer})
    def get(self, request):
        pref = self.get_object()
        if not pref:
            return Response({"detail": "Not a guardian."}, status=status.HTTP_403_FORBIDDEN)
        serializer = NotificationPreferenceSerializer(pref)
        return Response(serializer.data)

    @extend_schema(
        request=NotificationPreferenceSerializer,
        responses={200: NotificationPreferenceSerializer},
    )
    def patch(self, request):
        pref = self.get_object()
        if not pref:
            return Response({"detail": "Not a guardian."}, status=status.HTTP_403_FORBIDDEN)
        serializer = NotificationPreferenceSerializer(pref, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
