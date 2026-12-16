import json
import time
import uuid

from django.conf import settings
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import StudentProfile
from apps.accounts.permissions import IsAdmin, can_create_online_payment_order
from apps.demo.models import DemoOutboxEntry
from apps.fees.gateways import get_gateway
from apps.fees.services_payments import create_payment_order, handle_payment_webhook


def _demo_enabled() -> bool:
    return bool(getattr(settings, "DEMO_FEATURES_ENABLED", False))


class DemoOutboxListView(APIView):
    """Admin-only list of fake sends + demo OTP codes (staging only)."""

    permission_classes = [IsAdmin]

    def get(self, request):
        if not _demo_enabled():
            return Response(status=status.HTTP_404_NOT_FOUND)

        limit = min(int(request.query_params.get("limit", 100)), 200)
        rows = DemoOutboxEntry.objects.all()[:limit]
        return Response(
            {
                "count": DemoOutboxEntry.objects.count(),
                "results": [
                    {
                        "id": str(e.id),
                        "kind": e.kind,
                        "template_key": e.template_key,
                        "recipient_masked": e.recipient_masked,
                        "status": e.status,
                        "body_preview": e.body_preview,
                        "otp_code": e.otp_code if e.kind == DemoOutboxEntry.Kind.OTP else "",
                        "created_at": e.created_at.isoformat(),
                    }
                    for e in rows
                ],
            }
        )

    def delete(self, request):
        """Clear outbox before a live demo (staging admin only)."""
        if not _demo_enabled():
            return Response(status=status.HTTP_404_NOT_FOUND)
        deleted, _ = DemoOutboxEntry.objects.all().delete()
        return Response({"deleted": deleted})


class SimulatePaymentView(APIView):
    """
    Staging-only: create an order then drive the real webhook capture path
    with FakeGateway's accepted signature.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not _demo_enabled():
            return Response(status=status.HTTP_404_NOT_FOUND)

        if not settings.USE_FAKE_PAYMENT_GATEWAY:
            return Response(
                {
                    "error": (
                        "Simulate payment is only available when "
                        "USE_FAKE_PAYMENT_GATEWAY is true. "
                        "With Razorpay test keys, use the normal checkout."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        student_id = request.data.get("student_id")
        invoice_ids = request.data.get("invoice_ids")
        amount_paise = request.data.get("amount_paise", None)

        if not student_id or not invoice_ids:
            return Response(
                {"error": "student_id and invoice_ids are required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        student = StudentProfile.objects.filter(id=student_id).first()
        if not student or not can_create_online_payment_order(request.user, student):
            return Response({"error": "Invalid student"}, status=status.HTTP_403_FORBIDDEN)

        try:
            payment = create_payment_order(
                student,
                invoice_ids,
                amount_paise=amount_paise,
            )
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        order_id = payment.razorpay_order_id
        pay_id = f"pay_fake_{uuid.uuid4().hex[:14]}"
        event_id = f"evt_demo_{uuid.uuid4().hex}"

        gateway = get_gateway()
        if hasattr(gateway, "register_captured"):
            gateway.register_captured(
                pay_id, order_id, payment.amount_paise, int(time.time())
            )

        payload = {
            "id": event_id,
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": pay_id,
                        "order_id": order_id,
                        "amount": payment.amount_paise,
                        "status": "captured",
                        "method": "upi",
                    }
                }
            },
        }
        body = json.dumps(payload).encode("utf-8")
        try:
            handle_payment_webhook(body, "fake_valid_signature")
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        payment.refresh_from_db()

        # Ensure a receipt exists for the demo path even if Celery is slow/offline.
        receipt_id = None
        receipt_number = None
        try:
            from apps.fees.models import Receipt
            from apps.fees.receipts import generate_receipt_pdf

            receipt = generate_receipt_pdf(payment)
            if Receipt.objects.filter(payment=payment).count() != 1:
                raise RuntimeError("expected exactly one receipt for demo payment")
            receipt_id = str(receipt.id)
            receipt_number = receipt.receipt_number
        except Exception:
            pass

        return Response(
            {
                "id": str(payment.id),
                "razorpay_order_id": payment.razorpay_order_id,
                "razorpay_payment_id": payment.razorpay_payment_id,
                "amount_paise": payment.amount_paise,
                "status": payment.status,
                "is_amount_mismatch": payment.is_amount_mismatch,
                "receipt_id": receipt_id,
                "receipt_number": receipt_number,
            }
        )
