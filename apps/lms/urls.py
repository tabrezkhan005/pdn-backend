from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    LessonProgressViewSet,
    LessonViewSet,
    QuizAttemptViewSet,
    QuizQuestionViewSet,
    QuizViewSet,
)

router = DefaultRouter()
router.register(r"lessons", LessonViewSet, basename="lms-lessons")
router.register(r"quizzes", QuizViewSet, basename="lms-quizzes")
router.register(r"questions", QuizQuestionViewSet, basename="lms-questions")
router.register(r"attempts", QuizAttemptViewSet, basename="lms-attempts")
router.register(r"progress", LessonProgressViewSet, basename="lms-progress")

urlpatterns = [
    path("", include(router.urls)),
]
