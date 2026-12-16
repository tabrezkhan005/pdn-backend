from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .mobile_views import AppNotificationViewSet, DeviceView, NoticeView
from .views import (
    AdmissionEnquiryViewSet,
    BroadcastViewSet,
    ContactMessageViewSet,
    DemoBookingViewSet,
    MessageTemplateViewSet,
    NotificationPreferenceView,
    TrackedJoinLinkView,
)
from .webhooks import whatsapp_webhook

router = DefaultRouter()
router.register(r"enquiries", AdmissionEnquiryViewSet, basename="enquiry")
router.register(r"contact", ContactMessageViewSet, basename="contact")
router.register(r"demo-bookings", DemoBookingViewSet, basename="demo-booking")
router.register(r"broadcasts", BroadcastViewSet, basename="broadcast")
router.register(r"templates", MessageTemplateViewSet, basename="message-template")
router.register(r"notifications", AppNotificationViewSet, basename="app-notification")

urlpatterns = [
    path("whatsapp/webhook/", whatsapp_webhook, name="whatsapp-webhook"),
    path("join-link/", TrackedJoinLinkView.as_view(), name="tracked-join-link"),
    path("preferences/", NotificationPreferenceView.as_view(), name="notification-preferences"),
    path("devices/", DeviceView.as_view(), name="devices"),
    path("notices/", NoticeView.as_view(), name="notices"),
    path("", include(router.urls)),
]
