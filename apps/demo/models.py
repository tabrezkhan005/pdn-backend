from django.db import models

from common.models import TimeStampedModel


class DemoOutboxEntry(TimeStampedModel):
    """Staging-only record of fake outbound messages and demo OTP codes."""

    class Kind(models.TextChoices):
        EMAIL = "EMAIL", "Email"
        WHATSAPP = "WHATSAPP", "WhatsApp"
        OTP = "OTP", "OTP"

    kind = models.CharField(max_length=20, choices=Kind.choices, db_index=True)
    template_key = models.CharField(max_length=100, blank=True)
    recipient_masked = models.CharField(max_length=255)
    status = models.CharField(max_length=40, default="SENT")
    body_preview = models.TextField(blank=True)
    # Populated only for Kind.OTP under DEMO_FEATURES_ENABLED; never used in production.
    otp_code = models.CharField(max_length=12, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["-created_at", "kind"],
                name="demo_demoou_created_2dc503_idx",
            ),
        ]

    def __str__(self):
        return f"{self.kind} {self.template_key} → {self.recipient_masked}"
