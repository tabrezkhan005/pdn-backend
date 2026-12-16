from django.contrib import admin, messages
from django.utils import timezone

from .demo_bookings import confirm_demo_booking, set_demo_booking_status
from .models import (
    AdmissionEnquiry,
    Broadcast,
    ContactMessage,
    DemoBooking,
    InboundMessage,
    Message,
    MessageEvent,
    MessageTemplate,
    NotificationPreference,
    RawWebhookPayload,
    SuppressionEntry,
)


@admin.register(AdmissionEnquiry)
class AdmissionEnquiryAdmin(admin.ModelAdmin):
    list_display = (
        "student_name",
        "phone",
        "course_interest",
        "status",
        "consent_given",
        "created_at",
    )
    list_filter = ("status", "consent_given", "created_at")
    search_fields = ("student_name", "parent_name", "email", "phone")
    ordering = ("-created_at",)
    readonly_fields = (
        "consent_given",
        "consent_text_version",
        "consent_given_at",
        "consent_ip_hash",
        "privacy_policy_version",
    )


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "subject", "status", "consent_given", "created_at")
    list_filter = ("status", "consent_given", "created_at")
    search_fields = ("name", "email", "subject")
    ordering = ("-created_at",)
    readonly_fields = (
        "consent_given",
        "consent_text_version",
        "consent_given_at",
        "consent_ip_hash",
        "privacy_policy_version",
    )


@admin.register(DemoBooking)
class DemoBookingAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "status",
        "course",
        "branch",
        "preferred_date",
        "preferred_time_band",
        "enquiry",
        "confirmed_slot_at",
        "created_at",
    )
    list_filter = ("status", "preferred_time_band", "course", "branch", "preferred_date")
    search_fields = (
        "enquiry__student_name",
        "enquiry__parent_name",
        "enquiry__phone",
        "enquiry__email",
        "notes",
    )
    raw_id_fields = ("enquiry", "course", "branch", "handled_by")
    readonly_fields = ("created_at", "updated_at")
    actions = (
        "confirm_with_slot_now",
        "mark_cancelled",
        "mark_converted_manual",
    )

    @admin.action(description="Confirm with slot = now (audit + notify guardian)")
    def confirm_with_slot_now(self, request, queryset):
        ok = 0
        for booking in queryset:
            try:
                confirm_demo_booking(
                    booking=booking,
                    confirmed_slot_at=timezone.now(),
                    actor=request.user,
                )
                ok += 1
            except ValueError as exc:
                self.message_user(request, str(exc), messages.ERROR)
        self.message_user(request, f"Confirmed {ok} booking(s).", messages.SUCCESS)

    @admin.action(description="Mark cancelled (audit-logged)")
    def mark_cancelled(self, request, queryset):
        for booking in queryset:
            set_demo_booking_status(
                booking=booking,
                status=DemoBooking.Status.CANCELLED,
                actor=request.user,
            )
        self.message_user(request, f"Cancelled {queryset.count()} booking(s).")

    @admin.action(
        description="Mark CONVERTED (manual — does NOT create a student; see TODO in docs)"
    )
    def mark_converted_manual(self, request, queryset):
        for booking in queryset:
            set_demo_booking_status(
                booking=booking,
                status=DemoBooking.Status.CONVERTED,
                actor=request.user,
                notes="Marked converted manually; complete admission via existing student flow.",
            )
        self.message_user(
            request,
            "Marked converted. TODO: link StudentProfile via existing admission flow "
            "(no auto-enrolment).",
            messages.WARNING,
        )


@admin.register(MessageTemplate)
class MessageTemplateAdmin(admin.ModelAdmin):
    list_display = ("key", "channel", "category", "approval_status", "is_active")
    list_filter = ("channel", "category", "approval_status", "is_active")
    search_fields = ("key", "name_on_provider")


@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(admin.ModelAdmin):
    list_display = ("guardian", "whatsapp_transactional", "whatsapp_marketing")
    search_fields = ("guardian__user__phone", "guardian__user__email")


class MessageEventInline(admin.TabularInline):
    model = MessageEvent
    extra = 0
    readonly_fields = ("status", "provider_timestamp", "created_at", "raw_payload")


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = (
        "idempotency_key",
        "recipient",
        "channel",
        "template_key",
        "status",
        "created_at",
    )
    list_filter = ("status", "channel", "category", "template_key", "created_at")
    search_fields = ("idempotency_key", "recipient__phone", "recipient__email")
    readonly_fields = (
        "variables",
        "provider_message_id",
        "error_code",
        "error_detail",
        "queued_at",
        "sent_at",
        "delivered_at",
        "read_at",
        "attempts",
        "fallback_of",
        "estimated_cost_paise",
    )
    inlines = [MessageEventInline]

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(SuppressionEntry)
class SuppressionEntryAdmin(admin.ModelAdmin):
    list_display = ("recipient_value", "channel", "reason", "created_at")
    list_filter = ("channel", "reason")
    search_fields = ("recipient_value", "notes")


@admin.register(Broadcast)
class BroadcastAdmin(admin.ModelAdmin):
    list_display = ("name", "template", "status", "scheduled_at", "created_at")
    list_filter = ("status", "template__channel")
    search_fields = ("name",)
    readonly_fields = (
        "preview_count",
        "preview_cost_paise",
        "sent_count",
        "failed_count",
        "created_by",
    )


@admin.register(RawWebhookPayload)
class RawWebhookPayloadAdmin(admin.ModelAdmin):
    list_display = ("provider", "created_at")
    list_filter = ("provider", "created_at")
    readonly_fields = ("provider", "payload", "headers", "created_at", "updated_at")

    def has_change_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False


@admin.register(InboundMessage)
class InboundMessageAdmin(admin.ModelAdmin):
    list_display = ("sender", "provider", "is_handled", "created_at")
    list_filter = ("provider", "is_handled", "created_at")
    search_fields = ("sender", "body")
    readonly_fields = (
        "provider",
        "sender",
        "body",
        "provider_message_id",
        "created_at",
        "updated_at",
    )
