from django.contrib import admin

from .models import Lesson, Quiz, QuizAttempt, QuizQuestion


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = ("title", "course", "level", "order", "is_published")
    list_filter = ("is_published", "course")
    search_fields = ("title",)


class QuizQuestionInline(admin.TabularInline):
    model = QuizQuestion
    extra = 1


@admin.register(Quiz)
class QuizAdmin(admin.ModelAdmin):
    list_display = ("title", "course", "pass_score", "is_published")
    list_filter = ("is_published", "course")
    inlines = [QuizQuestionInline]


@admin.register(QuizAttempt)
class QuizAttemptAdmin(admin.ModelAdmin):
    list_display = ("quiz", "student", "score", "passed", "submitted_at")
    list_filter = ("passed",)
