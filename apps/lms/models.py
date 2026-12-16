import uuid

from django.db import models

from apps.academics.models import Course, Level
from apps.accounts.models import StudentProfile
from common.models import TimeStampedModel


class Lesson(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="lessons")
    level = models.ForeignKey(
        Level, on_delete=models.SET_NULL, null=True, blank=True, related_name="lessons"
    )
    title = models.CharField(max_length=255)
    body = models.TextField(blank=True)
    media_url = models.URLField(blank=True)
    order = models.PositiveIntegerField(default=0)
    is_published = models.BooleanField(default=False)

    class Meta(TimeStampedModel.Meta):
        ordering = ["course", "order", "title"]

    def __str__(self):
        return self.title


class Quiz(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="quizzes")
    level = models.ForeignKey(
        Level, on_delete=models.SET_NULL, null=True, blank=True, related_name="quizzes"
    )
    lesson = models.ForeignKey(
        Lesson, on_delete=models.SET_NULL, null=True, blank=True, related_name="quizzes"
    )
    title = models.CharField(max_length=255)
    pass_score = models.PositiveSmallIntegerField(default=60, help_text="Percent to pass")
    is_published = models.BooleanField(default=False)

    class Meta(TimeStampedModel.Meta):
        ordering = ["course", "title"]
        verbose_name_plural = "Quizzes"

    def __str__(self):
        return self.title


class QuizQuestion(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name="questions")
    stem = models.TextField()
    options = models.JSONField(help_text='List of option strings, e.g. ["A","B","C","D"]')
    correct_index = models.PositiveSmallIntegerField()
    order = models.PositiveIntegerField(default=0)

    class Meta(TimeStampedModel.Meta):
        ordering = ["quiz", "order"]

    def __str__(self):
        return f"{self.quiz.title}: {self.stem[:40]}"


class QuizAttempt(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name="attempts")
    student = models.ForeignKey(
        StudentProfile, on_delete=models.CASCADE, related_name="quiz_attempts"
    )
    answers = models.JSONField(
        default=dict, help_text="Map of question_id -> selected option index"
    )
    score = models.PositiveSmallIntegerField(null=True, blank=True)
    passed = models.BooleanField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)

    class Meta(TimeStampedModel.Meta):
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.student} / {self.quiz} ({self.score})"


class LessonProgress(TimeStampedModel):
    """Tracks whether a student completed a practice lesson / assignment."""

    class Status(models.TextChoices):
        NOT_STARTED = "NOT_STARTED", "Not started"
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        COMPLETED = "COMPLETED", "Completed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lesson = models.ForeignKey(Lesson, on_delete=models.CASCADE, related_name="progress")
    student = models.ForeignKey(
        StudentProfile, on_delete=models.CASCADE, related_name="lesson_progress"
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.NOT_STARTED
    )
    completed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta(TimeStampedModel.Meta):
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["lesson", "student"], name="unique_lesson_progress_per_student"
            )
        ]

    def __str__(self):
        return f"{self.student} / {self.lesson} ({self.status})"
