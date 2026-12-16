"""
DPDP helpers for public enquiry/contact consent (STAGE 2).

IP addresses are never stored raw — only HMAC-SHA256 with settings.IP_HASH_KEY.
Rotation: changing IP_HASH_KEY makes new hashes incomparable to old ones; old
hashes remain opaque one-way digests (document in RUNBOOK at STAGE 5).
"""

from __future__ import annotations

import hashlib
import hmac

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def get_client_ip(request) -> str | None:
    """
    Use REMOTE_ADDR only (safest without a trusted-proxy config).
    Do not honour X-Forwarded-For until reverse-proxy trust is explicit.
    """
    if request is None:
        return None
    ip = (request.META.get("REMOTE_ADDR") or "").strip()
    return ip or None


def hash_client_ip(ip: str | None) -> str:
    """Return hex HMAC-SHA256 of IP, or empty string if IP missing."""
    if not ip:
        return ""
    key = (getattr(settings, "IP_HASH_KEY", None) or "").strip()
    if not key:
        raise ImproperlyConfigured(
            "IP_HASH_KEY is required to hash consent IPs. "
            "Set a dedicated secret; never reuse DJANGO_SECRET_KEY."
        )
    return hmac.new(
        key.encode("utf-8"),
        ip.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
