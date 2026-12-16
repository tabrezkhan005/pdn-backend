import logging
from abc import ABC, abstractmethod
from typing import Any

from django.conf import settings

logger = logging.getLogger(__name__)

class NotificationClientError(Exception):
    def __init__(self, message, is_transient=False, provider_error_code=None):
        super().__init__(message)
        self.is_transient = is_transient
        self.provider_error_code = provider_error_code

class BaseWhatsAppClient(ABC):
    @abstractmethod
    def send_template(self, to: str, template_name: str, language: str, components: list) -> dict[str, Any]:
        pass

class BaseEmailClient(ABC):
    @abstractmethod
    def send_email(self, to: str, subject: str, html_body: str) -> dict[str, Any]:
        pass

class FakeWhatsAppClient(BaseWhatsAppClient):
    def send_template(self, to: str, template_name: str, language: str, components: list) -> dict[str, Any]:
        logger.info(f"FAKE WHATSAPP: Sending template {template_name} to {to}")
        from apps.demo.outbox import record_outbound

        preview = ""
        try:
            preview = str(components)[:200]
        except Exception:
            preview = ""
        record_outbound(
            kind="WHATSAPP",
            template_key=template_name,
            recipient=to,
            status="SENT",
            body_preview=preview,
        )
        return {
            "messages": [{"id": f"fake_wa_id_{to}_{template_name}"}]
        }

class FakeEmailClient(BaseEmailClient):
    def send_email(self, to: str, subject: str, html_body: str) -> dict[str, Any]:
        logger.info(f"FAKE EMAIL: Sending to {to}, Subject: {subject}")
        from apps.demo.outbox import record_outbound

        record_outbound(
            kind="EMAIL",
            template_key=subject or "email",
            recipient=to,
            status="SENT",
            body_preview=(html_body or "")[:200],
        )
        return {
            "message_id": f"fake_email_id_{to}"
        }

class CloudApiWhatsAppClient(BaseWhatsAppClient):
    def send_template(self, to: str, template_name: str, language: str, components: list) -> dict[str, Any]:
        import requests

        token = settings.WHATSAPP_TOKEN
        phone_number_id = settings.WHATSAPP_PHONE_NUMBER_ID
        version = settings.WHATSAPP_API_VERSION

        if not token or not phone_number_id:
            raise NotificationClientError("WhatsApp credentials not configured.", is_transient=False)

        url = f"https://graph.facebook.com/{version}/{phone_number_id}/messages"
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"
        }

        payload = {
            "messaging_product": "whatsapp",
            "to": to,
            "type": "template",
            "template": {
                "name": template_name,
                "language": {
                    "code": language
                },
                "components": components
            }
        }

        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=10)
        except requests.RequestException as e:
            raise NotificationClientError(
                f"Network error: {str(e)}", is_transient=True
            ) from e

        if resp.status_code >= 500 or resp.status_code == 429:
            raise NotificationClientError(f"Transient API Error: {resp.text}", is_transient=True)

        if resp.status_code >= 400:
            error_data = resp.json().get('error', {})
            err_code = error_data.get('code')
            raise NotificationClientError(f"Permanent API Error: {resp.text}", is_transient=False, provider_error_code=err_code)

        return resp.json()

class AnymailEmailClient(BaseEmailClient):
    def send_email(self, to: str, subject: str, html_body: str) -> dict[str, Any]:
        from django.core.mail import EmailMultiAlternatives

        msg = EmailMultiAlternatives(
            subject=subject,
            body="Please view this email in an HTML viewer.",
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[to]
        )
        msg.attach_alternative(html_body, "text/html")

        try:
            msg.send()
            return {
                "message_id": msg.anymail_status.message_id
                if hasattr(msg, "anymail_status")
                else "unknown"
            }
        except Exception as e:
            raise NotificationClientError(f"Email failed: {str(e)}", is_transient=True) from e

def get_whatsapp_client() -> BaseWhatsAppClient:
    if settings.USE_FAKE_COMMUNICATIONS:
        return FakeWhatsAppClient()
    return CloudApiWhatsAppClient()

def get_email_client() -> BaseEmailClient:
    if settings.USE_FAKE_COMMUNICATIONS:
        return FakeEmailClient()
    return AnymailEmailClient()
