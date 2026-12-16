from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .teacher_views import TeacherBatchViewSet, TeacherDashboardView, TeacherStudentViewSet

router = DefaultRouter()
router.register(r"students", TeacherStudentViewSet, basename="teacher-students")
router.register(r"batches", TeacherBatchViewSet, basename="teacher-batches")

urlpatterns = [
    path("dashboard/", TeacherDashboardView.as_view(), name="teacher-dashboard"),
    path("", include(router.urls)),
]
