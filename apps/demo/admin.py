from django.contrib import admin

from .models import DemoOutboxEntry


@admin.register(DemoOutboxEntry)
class DemoOutboxEntryAdmin(admin.ModelAdmin):
    list_display = (
        "kind",
        "template_key",
        "recipient_masked",
        "status",
        "created_at",
    )
    list_filter = ("kind", "status")
    readonly_fields = (
        "kind",
        "template_key",
        "recipient_masked",
        "status",
        "body_preview",
        "otp_code",
        "created_at",
        "updated_at",
    )
