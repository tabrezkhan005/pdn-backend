import logging
import random
import time
from typing import Protocol

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)


class OTPDelivery(Protocol):
    def send_otp(self, phone: str, otp: str) -> None: ...


class ConsoleOTPDelivery:
    def send_otp(self, phone: str, otp: str) -> None:
        # Never log OTP codes outside DEBUG (production has DEBUG=False).
        if settings.DEBUG:
            logger.info("OTP for %s: %s", phone, otp)


class WhatsAppOTPDelivery:
    def send_otp(self, phone: str, otp: str) -> None:
        from apps.accounts.models import User
        from apps.communications.models import Message
        from apps.communications.services import notify

        user = User.objects.filter(phone=phone).first()
        if not user:
            logger.warning("No user found for phone %s to send OTP.", phone)
            return

        # Bucket matches OTP cache TTL so retries share a key without embedding the code.
        bucket = int(time.time() // OTPService.CACHE_TIMEOUT)
        notify(
            event_key="otp_delivery",
            recipient=user,
            student=None,
            variables={},  # never persist OTP in Message.variables
            category=Message.Category.TRANSACTIONAL,
            idempotency_key=f"otp_{user.id}_login_{bucket}",
            sensitive_variables={"1": otp},
        )


def get_otp_delivery() -> OTPDelivery:
    """
    Factory:
    - Staging demo: DemoOTPDelivery (OTP visible in admin outbox only).
    - DEBUG local: console (never logs OTP when DEBUG is False).
    - Otherwise: WhatsApp via notify() without persisting OTP in Message.variables.
    """
    if getattr(settings, "DEMO_FEATURES_ENABLED", False):
        from apps.demo.otp import DemoOTPDelivery

        return DemoOTPDelivery()
    if settings.DEBUG:
        return ConsoleOTPDelivery()
    return WhatsAppOTPDelivery()


class OTPService:
    CACHE_TIMEOUT = 300  # 5 minutes
    MAX_ATTEMPTS = 5

    @classmethod
    def generate_and_send(cls, phone: str) -> bool:
        otp = f"{random.randint(0, 999999):06d}"

        from django.contrib.auth.hashers import make_password

        hashed_otp = make_password(otp)

        cache.set(f"otp_hash_{phone}", hashed_otp, timeout=cls.CACHE_TIMEOUT)
        cache.set(f"otp_attempts_{phone}", 0, timeout=cls.CACHE_TIMEOUT)

        delivery = get_otp_delivery()
        delivery.send_otp(phone, otp)
        return True

    @classmethod
    def verify(cls, phone: str, otp: str) -> bool:
        attempts = cache.get(f"otp_attempts_{phone}", default=None)
        if attempts is None or attempts >= cls.MAX_ATTEMPTS:
            return False

        hashed_otp = cache.get(f"otp_hash_{phone}")
        if not hashed_otp:
            return False

        from django.contrib.auth.hashers import check_password

        if check_password(otp, hashed_otp):
            cache.delete(f"otp_hash_{phone}")
            cache.delete(f"otp_attempts_{phone}")
            return True

        cache.incr(f"otp_attempts_{phone}")
        return False
