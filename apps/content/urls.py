from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    EventViewSet,
    GalleryCategoryViewSet,
    GalleryItemViewSet,
    PageViewSet,
    ResourceViewSet,
    TestimonialViewSet,
)

router = DefaultRouter()
router.register(r"pages", PageViewSet)
router.register(r"events", EventViewSet)
router.register(r"gallery-categories", GalleryCategoryViewSet)
router.register(r"gallery", GalleryItemViewSet)
router.register(r"testimonials", TestimonialViewSet)
router.register(r"resources", ResourceViewSet, basename="resource")

urlpatterns = [
    path("", include(router.urls)),
]
