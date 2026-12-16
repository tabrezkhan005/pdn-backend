"""Staging OTP delivery: records codes in the demo outbox for admin login demos."""

from apps.accounts.otp import WhatsAppOTPDelivery
from apps.demo.outbox import record_otp


class DemoOTPDelivery:
    def send_otp(self, phone: str, otp: str) -> None:
        record_otp(phone=phone, otp=otp)
        WhatsAppOTPDelivery().send_otp(phone, otp)
