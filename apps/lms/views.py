from django.utils import timezone
from rest_framework import filters, mixins, response, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated

from apps.accounts.models import StudentProfile
from apps.accounts.permissions import IsAdmin
from apps.accounts.scopes import scope_students

from .models import Lesson, LessonProgress, Quiz, QuizAttempt, QuizQuestion
from .serializers import (
    LessonProgressSerializer,
    LessonSerializer,
    QuizAttemptSerializer,
    QuizDetailSerializer,
    QuizQuestionSerializer,
    QuizSerializer,
    QuizSubmitSerializer,
    QuizTakeSerializer,
    can_access_student,
    grade_attempt,
    student_for_user,
)


class LessonViewSet(viewsets.ModelViewSet):
    serializer_class = LessonSerializer
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["title"]
    ordering_fields = ["order", "title", "created_at"]

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [IsAuthenticated()]
        return [IsAdmin()]

    def get_queryset(self):
        qs = Lesson.objects.select_related("course", "level").all()
        user = self.request.user
        if user.role != "ADMIN":
            qs = qs.filter(is_published=True)
        course = self.request.query_params.get("course")
        if course:
            qs = qs.filter(course_id=course)
        return qs

    @action(detail=True, methods=["post"], url_path="complete")
    def complete(self, request, pk=None):
        lesson = self.get_object()
        student = student_for_user(request.user)
        student_id = request.data.get("student_id")
        if request.user.role in ("ADMIN", "GUARDIAN", "STAFF") and student_id:
            from apps.accounts.models import StudentProfile

            student = StudentProfile.objects.filter(id=student_id).first()
            if student and not can_access_student(request.user, student):
                return response.Response({"detail": "Forbidden"}, status=403)
        if not student:
            return response.Response({"detail": "Student required"}, status=400)
        progress, _ = LessonProgress.objects.update_or_create(
            lesson=lesson,
            student=student,
            defaults={
                "status": LessonProgress.Status.COMPLETED,
                "completed_at": timezone.now(),
            },
        )
        return response.Response(LessonProgressSerializer(progress).data)


class LessonProgressViewSet(viewsets.ModelViewSet):
    serializer_class = LessonProgressSerializer
    permission_classes = [IsAuthenticated]

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [IsAuthenticated()]
        return [IsAdmin()]

    def get_queryset(self):
        qs = LessonProgress.objects.select_related("lesson", "student", "lesson__course")
        user = self.request.user
        student = self.request.query_params.get("student")
        if student:
            qs = qs.filter(student_id=student)
        if user.role == "ADMIN":
            return qs
        me = student_for_user(user)
        if me:
            return qs.filter(student=me)
        if user.role == "STAFF":
            allowed = scope_students(StudentProfile.objects.all(), user).values_list(
                "id", flat=True
            )
            return qs.filter(student_id__in=allowed)
        return qs.none()


class QuizViewSet(viewsets.ModelViewSet):
    filter_backends = [filters.SearchFilter]
    search_fields = ["title"]

    def get_permissions(self):
        if self.action in ("list", "retrieve", "take", "start", "submit"):
            return [IsAuthenticated()]
        return [IsAdmin()]

    def get_serializer_class(self):
        if self.action == "retrieve" and self.request.user.role == "ADMIN":
            return QuizDetailSerializer
        if self.action in ("take", "retrieve") and self.request.user.role != "ADMIN":
            return QuizTakeSerializer
        return QuizSerializer

    def get_queryset(self):
        qs = Quiz.objects.select_related("course", "level", "lesson").prefetch_related(
            "questions"
        )
        if self.request.user.role != "ADMIN":
            qs = qs.filter(is_published=True)
        return qs

    @action(detail=True, methods=["get"])
    def take(self, request, pk=None):
        quiz = self.get_object()
        return response.Response(QuizTakeSerializer(quiz).data)

    @action(detail=True, methods=["post"])
    def start(self, request, pk=None):
        quiz = self.get_object()
        student = student_for_user(request.user)
        student_id = request.data.get("student_id")
        if request.user.role in ("ADMIN", "GUARDIAN") and student_id:
            from apps.accounts.models import StudentProfile

            student = StudentProfile.objects.filter(id=student_id).first()
            if not student or not can_access_student(request.user, student):
                return response.Response({"detail": "Forbidden"}, status=403)
        if not student:
            return response.Response({"detail": "No student profile"}, status=400)
        attempt = QuizAttempt.objects.create(quiz=quiz, student=student, answers={})
        return response.Response(
            QuizAttemptSerializer(attempt).data, status=status.HTTP_201_CREATED
        )

    @action(detail=True, methods=["post"], url_path=r"attempts/(?P<attempt_id>[^/.]+)/submit")
    def submit(self, request, pk=None, attempt_id=None):
        quiz = self.get_object()
        attempt = QuizAttempt.objects.filter(id=attempt_id, quiz=quiz).first()
        if not attempt:
            return response.Response({"detail": "Attempt not found"}, status=404)
        if not can_access_student(request.user, attempt.student):
            return response.Response({"detail": "Forbidden"}, status=403)
        if attempt.submitted_at:
            return response.Response({"detail": "Already submitted"}, status=400)
        ser = QuizSubmitSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        grade_attempt(attempt, ser.validated_data["answers"])
        return response.Response(QuizAttemptSerializer(attempt).data)


class QuizQuestionViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAdmin]
    serializer_class = QuizQuestionSerializer
    queryset = QuizQuestion.objects.select_related("quiz").all()

    def get_queryset(self):
        qs = super().get_queryset()
        quiz = self.request.query_params.get("quiz")
        return qs.filter(quiz_id=quiz) if quiz else qs


class QuizAttemptViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsAuthenticated]
    serializer_class = QuizAttemptSerializer

    def get_queryset(self):
        qs = QuizAttempt.objects.select_related("quiz", "student").all()
        user = self.request.user
        if user.role == "ADMIN":
            return qs
        student = student_for_user(user)
        if student:
            return qs.filter(student=student)
        if user.role == "GUARDIAN":
            from apps.accounts.models import StudentProfile
            from apps.accounts.scopes import scope_students

            return qs.filter(student__in=scope_students(StudentProfile.objects.all(), user))
        return qs.none()
