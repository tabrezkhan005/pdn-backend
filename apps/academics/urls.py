from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    BranchViewSet,
    CertificateListView,
    CourseViewSet,
    FacultyViewSet,
    IssueCertificateView,
    PublicCertificateVerificationView,
)

router = DefaultRouter()
router.register(r"courses", CourseViewSet)
router.register(r"branches", BranchViewSet)
router.register(r"faculty", FacultyViewSet)

urlpatterns = [
    path("", include(router.urls)),
    path("certificates/", CertificateListView.as_view(), name="certificate-list"),
    path("certificates/issue/", IssueCertificateView.as_view(), name="issue-certificate"),
    path(
        "certificates/<str:certificate_id>/verify/",
        PublicCertificateVerificationView.as_view(),
        name="verify-certificate",
    ),
]
