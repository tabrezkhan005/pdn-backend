"""Email password-reset tokens for portal and mobile users."""

from __future__ import annotations

import logging
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import EmailMultiAlternatives
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from .models import User

logger = logging.getLogger(__name__)

PLACEHOLDER_EMAIL_DOMAINS = frozenset({"pdn.local", "demo.pdn.test"})
GENERIC_FORGOT_DETAIL = (
    "If that account has an email on file, we sent a reset link."
)
APP_RESET_SCHEME = "pdnkuchipudi"


def is_deliverable_email(email: str) -> bool:
    value = (email or "").strip().lower()
    if "@" not in value:
        return False
    domain = value.rsplit("@", 1)[1]
    return bool(domain) and domain not in PLACEHOLDER_EMAIL_DOMAINS


def lookup_user(identifier: str) -> User | None:
    raw = (identifier or "").strip()
    if not raw:
        return None
    user = User.objects.filter(username__iexact=raw, is_active=True).first()
    if user is None and "@" in raw:
        user = User.objects.filter(email__iexact=raw, is_active=True).first()
    return user


def destination_email(user: User) -> str:
    """Prefer the account email; students with a placeholder fall back to the guardian."""
    if is_deliverable_email(user.email):
        return user.email.strip()
    if user.role == User.Role.STUDENT:
        profile = getattr(user, "student_profile", None)
        guardian_user = getattr(getattr(profile, "guardian", None), "user", None)
        guardian_email = getattr(guardian_user, "email", "")
        if is_deliverable_email(guardian_email):
            return guardian_email.strip()
    return ""


def encode_uid(user: User) -> str:
    return urlsafe_base64_encode(force_bytes(user.pk))


def user_from_uid(uidb64: str) -> User | None:
    try:
        pk = force_str(urlsafe_base64_decode(uidb64))
        return User.objects.filter(pk=pk, is_active=True).first()
    except (TypeError, ValueError, OverflowError):
        return None


def reset_links(user: User) -> dict[str, str]:
    uid = encode_uid(user)
    token = default_token_generator.make_token(user)
    query = urlencode({"uid": uid, "token": token})
    frontend = (getattr(settings, "FRONTEND_URL", "") or "").rstrip("/")
    web = f"{frontend}/reset-password?{query}" if frontend else ""
    app = f"{APP_RESET_SCHEME}://reset-password?{query}"
    return {"uid": uid, "token": token, "web": web, "app": app}


def send_reset_email(user: User, to_email: str) -> None:
    links = reset_links(user)
    school = getattr(settings, "SCHOOL_NAME", "Perin Devi Natyalayam")
    name = user.get_full_name() or user.username
    subject = f"Reset your {school} password"
    text = (
        f"Namaskaram {name},\n\n"
        f"Someone asked to reset the password for username {user.username}.\n\n"
        f"Open this link to choose a new password:\n{links['web'] or links['app']}\n\n"
        f"On the PDN app you can also open:\n{links['app']}\n\n"
        "If you did not ask for this, you can ignore this email.\n"
    )
    web_html = (
        f'<p><a href="{links["web"]}">Choose a new password</a></p>'
        if links["web"]
        else ""
    )
    html = (
        f"<p>Namaskaram {name},</p>"
        f"<p>Someone asked to reset the password for username "
        f"<strong>{user.username}</strong>.</p>"
        f"{web_html}"
        f'<p>On the PDN app you can also <a href="{links["app"]}">open this reset link</a>.</p>'
        "<p>If you did not ask for this, you can ignore this email.</p>"
    )
    message = EmailMultiAlternatives(
        subject=subject,
        body=text,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[to_email],
    )
    message.attach_alternative(html, "text/html")
    message.send()
    if getattr(settings, "DEMO_FEATURES_ENABLED", False):
        from apps.demo.outbox import record_outbound

        record_outbound(
            kind="EMAIL",
            template_key="password_reset",
            recipient=to_email,
            body_preview=text,
        )


def request_password_reset(identifier: str) -> None:
    """Always succeed from the caller's point of view. Never reveal account existence."""
    user = lookup_user(identifier)
    if user is None:
        return
    to_email = destination_email(user)
    if not to_email:
        logger.info("Password reset skipped for %s: no deliverable email", user.pk)
        return
    try:
        send_reset_email(user, to_email)
    except Exception:
        logger.exception("Password reset email failed for user %s", user.pk)


def confirm_password_reset(uidb64: str, token: str, password: str) -> User:
    user = user_from_uid(uidb64)
    if user is None or not default_token_generator.check_token(user, token):
        raise ValueError("This reset link is invalid or has expired.")
    if len(password) < 6:
        raise ValueError("Use at least 6 characters.")
    user.set_password(password)
    user.save(update_fields=["password"])
    return user
