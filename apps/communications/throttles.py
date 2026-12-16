from rest_framework.throttling import AnonRateThrottle


class EnquiryRateThrottle(AnonRateThrottle):
    scope = "enquiry"


class ContactRateThrottle(AnonRateThrottle):
    scope = "contact"


class DemoBookingRateThrottle(AnonRateThrottle):
    scope = "demo_booking"
