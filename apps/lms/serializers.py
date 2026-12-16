from django.utils import timezone
from rest_framework import serializers

from apps.accounts.models import StudentProfile
from apps.accounts.scopes import scope_students

from .models import Lesson, LessonProgress, Quiz, QuizAttempt, QuizQuestion


class LessonSerializer(serializers.ModelSerializer):
    course_title = serializers.CharField(source="course.title", read_only=True)

    class Meta:
        model = Lesson
        fields = "__all__"


class QuizQuestionSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuizQuestion
        fields = "__all__"


class QuizQuestionPublicSerializer(serializers.ModelSerializer):
    """Hide correct answer from students until after submit."""

    class Meta:
        model = QuizQuestion
        fields = ["id", "stem", "options", "order"]


class QuizSerializer(serializers.ModelSerializer):
    course_title = serializers.CharField(source="course.title", read_only=True)
    question_count = serializers.IntegerField(source="questions.count", read_only=True)

    class Meta:
        model = Quiz
        fields = "__all__"


class QuizDetailSerializer(QuizSerializer):
    questions = QuizQuestionSerializer(many=True, read_only=True)


class QuizTakeSerializer(serializers.ModelSerializer):
    questions = QuizQuestionPublicSerializer(many=True, read_only=True)

    class Meta:
        model = Quiz
        fields = ["id", "title", "pass_score", "course", "lesson", "questions"]


class QuizAttemptSerializer(serializers.ModelSerializer):
    quiz_title = serializers.CharField(source="quiz.title", read_only=True)
    student_name = serializers.CharField(source="student.full_name", read_only=True)

    class Meta:
        model = QuizAttempt
        fields = "__all__"
        read_only_fields = ["score", "passed", "submitted_at"]


class QuizSubmitSerializer(serializers.Serializer):
    answers = serializers.DictField(
        child=serializers.IntegerField(min_value=0),
        help_text="question_id -> selected option index",
    )


class LessonProgressSerializer(serializers.ModelSerializer):
    lesson_title = serializers.CharField(source="lesson.title", read_only=True)
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    course_title = serializers.CharField(source="lesson.course.title", read_only=True)

    class Meta:
        model = LessonProgress
        fields = "__all__"


def grade_attempt(attempt: QuizAttempt, answers: dict) -> QuizAttempt:
    questions = list(attempt.quiz.questions.all())
    if not questions:
        attempt.score = 0
        attempt.passed = False
        attempt.answers = answers
        attempt.submitted_at = timezone.now()
        attempt.save()
        return attempt

    correct = 0
    for q in questions:
        selected = answers.get(str(q.id), answers.get(q.id))
        if selected is not None and int(selected) == q.correct_index:
            correct += 1
    score = int(round(100 * correct / len(questions)))
    attempt.answers = answers
    attempt.score = score
    attempt.passed = score >= attempt.quiz.pass_score
    attempt.submitted_at = timezone.now()
    attempt.save()
    return attempt


def student_for_user(user) -> StudentProfile | None:
    if user.role == "STUDENT" and hasattr(user, "student_profile"):
        return user.student_profile
    return None


def can_access_student(user, student: StudentProfile) -> bool:
    if user.role == "ADMIN":
        return True
    return scope_students(StudentProfile.objects.filter(pk=student.pk), user).exists()
