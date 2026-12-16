from django.db import models

from common.models import TimeStampedModel


class AdmissionEnquiry(TimeStampedModel):
    STATUS_CHOICES = (
        ("NEW", "New"),
        ("CONTACTED", "Contacted"),
        ("ENROLLED", "Enrolled"),
        ("CLOSED", "Closed"),
    )

    student_name = models.CharField(max_length=255)
    parent_name = models.CharField(max_length=255, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50)
    course_interest = models.CharField(max_length=255, blank=True)
    message = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="NEW")
    internal_notes = models.TextField(blank=True)

    # DPDP public-form consent (anonymous — no GuardianProfile yet).
    # Existing rows stay NULL (unknown); never backfill True.
    consent_given = models.BooleanField(null=True, blank=True)
    consent_text_version = models.CharField(max_length=64, blank=True)
    consent_given_at = models.DateTimeField(null=True, blank=True)
    consent_ip_hash = models.CharField(
        max_length=64,
        blank=True,
        help_text="HMAC-SHA256 of client IP with IP_HASH_KEY; never store raw IP.",
    )
    privacy_policy_version = models.CharField(max_length=64, blank=True)

    class Meta(TimeStampedModel.Meta):
        verbose_name_plural = "Admission Enquiries"
        ordering = ["-created_at"]

    def __str__(self):
        return f"Enquiry: {self.student_name} ({self.status})"


class DemoBooking(TimeStampedModel):
    """Public demo-class request linked to an admission enquiry (D6)."""

    class TimeBand(models.TextChoices):
        MORNING = "MORNING", "Morning"
        AFTERNOON = "AFTERNOON", "Afternoon"
        EVENING = "EVENING", "Evening"

    class Status(models.TextChoices):
        REQUESTED = "REQUESTED", "Requested"
        CONFIRMED = "CONFIRMED", "Confirmed"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"
        NO_SHOW = "NO_SHOW", "No show"
        CONVERTED = "CONVERTED", "Converted"

    enquiry = models.ForeignKey(
        AdmissionEnquiry,
        on_delete=models.PROTECT,
        related_name="demo_bookings",
    )
    course = models.ForeignKey(
        "academics.Course",
        on_delete=models.PROTECT,
        related_name="demo_bookings",
    )
    branch = models.ForeignKey(
        "academics.Branch",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="demo_bookings",
    )
    preferred_date = models.DateField()
    preferred_time_band = models.CharField(max_length=20, choices=TimeBand.choices)
    alternative_note = models.TextField(blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.REQUESTED
    )
    confirmed_slot_at = models.DateTimeField(null=True, blank=True)
    handled_by = models.ForeignKey(
        "accounts.User",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="demo_bookings_handled",
    )
    notes = models.TextField(blank=True, help_text="Internal staff notes only.")

    class Meta(TimeStampedModel.Meta):
        ordering = ["-created_at"]
        verbose_name = "Demo booking"
        verbose_name_plural = "Demo bookings"

    def __str__(self):
        return f"Demo {self.status} for {self.enquiry_id} on {self.preferred_date}"


class ContactMessage(TimeStampedModel):
    STATUS_CHOICES = (
        ("NEW", "New"),
        ("READ", "Read"),
        ("REPLIED", "Replied"),
    )

    name = models.CharField(max_length=255)
    email = models.EmailField()
    phone = models.CharField(max_length=50, blank=True)
    subject = models.CharField(max_length=255)
    message = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="NEW")

    consent_given = models.BooleanField(null=True, blank=True)
    consent_text_version = models.CharField(max_length=64, blank=True)
    consent_given_at = models.DateTimeField(null=True, blank=True)
    consent_ip_hash = models.CharField(
        max_length=64,
        blank=True,
        help_text="HMAC-SHA256 of client IP with IP_HASH_KEY; never store raw IP.",
    )
    privacy_policy_version = models.CharField(max_length=64, blank=True)

    class Meta(TimeStampedModel.Meta):
        ordering = ["-created_at"]

    def __str__(self):
        return f"Message from {self.name} - {self.subject}"

class MessageTemplate(TimeStampedModel):
    class Channel(models.TextChoices):
        WHATSAPP = "WHATSAPP", "WhatsApp"
        EMAIL = "EMAIL", "Email"

    class Category(models.TextChoices):
        UTILITY = "UTILITY", "Utility"
        AUTHENTICATION = "AUTHENTICATION", "Authentication"
        MARKETING = "MARKETING", "Marketing"

    class ApprovalStatus(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        SUBMITTED = "SUBMITTED", "Submitted"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        PAUSED = "PAUSED", "Paused"

    key = models.CharField(max_length=100, help_text="Internal key, e.g. fee_invoice_issued")
    channel = models.CharField(max_length=20, choices=Channel.choices)
    name_on_provider = models.CharField(max_length=255, blank=True, help_text="Name on Meta/Provider")
    language = models.CharField(max_length=10, default="en")
    category = models.CharField(max_length=20, choices=Category.choices)
    body_preview = models.TextField(blank=True)
    variable_names = models.JSONField(default=list, blank=True, help_text="List of expected variables")
    approval_status = models.CharField(max_length=20, choices=ApprovalStatus.choices, default=ApprovalStatus.DRAFT)
    is_active = models.BooleanField(default=True)

    class Meta:
        unique_together = (('key', 'channel'),)

    def __str__(self):
        return f"{self.key} ({self.channel})"

class NotificationPreference(TimeStampedModel):
    guardian = models.OneToOneField('accounts.GuardianProfile', on_delete=models.CASCADE, related_name="notification_preferences")

    # We store boolean preferences for categories
    whatsapp_transactional = models.BooleanField(default=True)
    email_transactional = models.BooleanField(default=True)

    whatsapp_reminders = models.BooleanField(default=True)
    email_reminders = models.BooleanField(default=True)

    whatsapp_announcements = models.BooleanField(default=True)
    email_announcements = models.BooleanField(default=True)

    whatsapp_marketing = models.BooleanField(default=False) # Requires opt-in
    email_marketing = models.BooleanField(default=False)

    def __str__(self):
        return f"Prefs for {self.guardian.user.phone}"

class Broadcast(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        PREVIEWING = "PREVIEWING", "Previewing"
        PREVIEWED = "PREVIEWED", "Previewed"
        SENDING = "SENDING", "Sending"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"

    name = models.CharField(max_length=255)
    template = models.ForeignKey(MessageTemplate, on_delete=models.PROTECT)
    audience_filter = models.JSONField(default=dict, blank=True, help_text="Filter criteria for audience")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)

    preview_count = models.IntegerField(default=0)
    preview_cost_paise = models.IntegerField(default=0)
    sent_count = models.IntegerField(default=0)
    failed_count = models.IntegerField(default=0)

    created_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True, related_name="broadcasts")
    scheduled_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.name

class Message(TimeStampedModel):
    class Status(models.TextChoices):
        QUEUED = "QUEUED", "Queued"
        SENDING = "SENDING", "Sending"
        SENT = "SENT", "Sent"
        DELIVERED = "DELIVERED", "Delivered"
        READ = "READ", "Read"
        FAILED = "FAILED", "Failed"
        SUPPRESSED = "SUPPRESSED", "Suppressed"
        EXPIRED = "EXPIRED", "Expired"

    class Category(models.TextChoices):
        TRANSACTIONAL = "TRANSACTIONAL", "Transactional"
        REMINDERS = "REMINDERS", "Reminders"
        ANNOUNCEMENTS = "ANNOUNCEMENTS", "Announcements"
        MARKETING = "MARKETING", "Marketing"

    recipient = models.ForeignKey('accounts.User', on_delete=models.CASCADE, related_name="messages")
    student = models.ForeignKey('accounts.StudentProfile', on_delete=models.SET_NULL, null=True, blank=True, related_name="messages")
    broadcast = models.ForeignKey(Broadcast, on_delete=models.SET_NULL, null=True, blank=True, related_name="messages")
    channel = models.CharField(max_length=20, choices=MessageTemplate.Channel.choices)
    template_key = models.CharField(max_length=100)
    category = models.CharField(max_length=20, choices=Category.choices)
    variables = models.JSONField(default=dict, blank=True)
    idempotency_key = models.CharField(max_length=255, unique=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)

    # null distinguishes "not yet sent" from empty provider id; DJ001 waived intentionally.
    provider_message_id = models.CharField(  # noqa: DJ001
        max_length=255, blank=True, null=True, db_index=True
    )
    error_code = models.CharField(max_length=100, blank=True)
    error_detail = models.TextField(blank=True)

    queued_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)

    attempts = models.IntegerField(default=0)
    fallback_of = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, related_name="fallbacks")
    estimated_cost_paise = models.IntegerField(null=True, blank=True)

    # Generic relation to related object
    related_object_type = models.CharField(max_length=255, blank=True)
    related_object_id = models.CharField(max_length=255, blank=True)

    def __str__(self):
        return f"{self.idempotency_key} - {self.status}"

class MessageEvent(TimeStampedModel):
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="events")
    status = models.CharField(max_length=20, choices=Message.Status.choices)
    provider_timestamp = models.DateTimeField(null=True, blank=True)
    raw_payload = models.JSONField(null=True, blank=True)

    def __str__(self):
        return f"{self.message.idempotency_key} -> {self.status}"

class SuppressionEntry(TimeStampedModel):
    class Reason(models.TextChoices):
        BOUNCED = "BOUNCED", "Bounced"
        COMPLAINED = "COMPLAINED", "Complained"
        INVALID_NUMBER = "INVALID_NUMBER", "Invalid Number"
        OPTED_OUT = "OPTED_OUT", "Opted Out"
        TEMPLATE_REJECTED = "TEMPLATE_REJECTED", "Template Rejected"

    recipient_value = models.CharField(max_length=255, help_text="Email or phone number", unique=True)
    channel = models.CharField(max_length=20, choices=MessageTemplate.Channel.choices)
    reason = models.CharField(max_length=50, choices=Reason.choices)
    notes = models.TextField(blank=True)

    def __str__(self):
        return f"{self.recipient_value} suppressed ({self.reason})"

class RawWebhookPayload(TimeStampedModel):
    provider = models.CharField(max_length=50)
    payload = models.JSONField()
    headers = models.JSONField(blank=True, default=dict)

    class Meta(TimeStampedModel.Meta):
        ordering = ["-created_at"]
        verbose_name_plural = "Raw Webhook Payloads"

class InboundMessage(TimeStampedModel):
    provider = models.CharField(max_length=50)
    sender = models.CharField(max_length=255)
    body = models.TextField(blank=True)
    provider_message_id = models.CharField(max_length=255, unique=True)
    is_handled = models.BooleanField(default=False)

    class Meta(TimeStampedModel.Meta):
        ordering = ["-created_at"]

    def __str__(self):
        return f"Inbound from {self.sender}"


class Device(TimeStampedModel):
    """A mobile app install that can receive FCM push notifications."""

    class Platform(models.TextChoices):
        ANDROID = "ANDROID", "Android"
        IOS = "IOS", "iOS"

    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="devices")
    token = models.CharField(max_length=512, unique=True)
    platform = models.CharField(max_length=10, choices=Platform.choices)
    last_seen_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user_id} {self.platform}"


class AppNotification(TimeStampedModel):
    """In-app inbox entry shown in the mobile Notices tab; mirrored as a push."""

    user = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="app_notifications"
    )
    student = models.ForeignKey(
        "accounts.StudentProfile", on_delete=models.SET_NULL, null=True, blank=True
    )
    event_key = models.CharField(max_length=100)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    data = models.JSONField(default=dict, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta(TimeStampedModel.Meta):
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"])]

    def __str__(self):
        return f"{self.user_id}: {self.title}"
