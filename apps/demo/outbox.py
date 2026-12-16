"""Helpers to record fake outbound traffic into the staging demo outbox."""

from __future__ import annotations

from django.conf import settings


def mask_recipient(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return "***"
    if "@" in value:
        local, _, domain = value.partition("@")
        if len(local) <= 1:
            return f"*@{domain}"
        return f"{local[0]}***@{domain}"
    digits = "".join(c for c in value if c.isdigit())
    if len(digits) >= 4:
        hidden = max(0, len(digits) - 4)
        return f"{'*' * hidden}{digits[-4:]}"
    return "***"


def record_outbound(
    *,
    kind: str,
    template_key: str,
    recipient: str,
    status: str = "SENT",
    body_preview: str = "",
    otp_code: str = "",
) -> None:
    if not getattr(settings, "DEMO_FEATURES_ENABLED", False):
        return
    from apps.demo.models import DemoOutboxEntry

    DemoOutboxEntry.objects.create(
        kind=kind,
        template_key=template_key or "",
        recipient_masked=mask_recipient(recipient),
        status=status,
        body_preview=(body_preview or "")[:500],
        otp_code=otp_code or "",
    )


def record_otp(*, phone: str, otp: str) -> None:
    record_outbound(
        kind="OTP",
        template_key="otp_delivery",
        recipient=phone,
        status="SENT",
        body_preview="Demo OTP (staging only)",
        otp_code=otp,
    )
