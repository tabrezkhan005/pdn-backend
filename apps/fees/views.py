from datetime import date

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response

from apps.accounts.models import StudentProfile
from apps.accounts.permissions import IsAdmin, can_access_payment, can_create_online_payment_order
from apps.accounts.scopes import scope_students

from .gateways import get_gateway
from .models import Invoice, Payment, ReconciliationReport
from .services_payments import create_payment_order, handle_payment_webhook, refund_payment
from .services_reconciliation import run_daily_reconciliation
from .services_statements import build_fee_statement


class InvoiceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Invoice
        fields = "__all__"


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = "__all__"


class ReconciliationReportSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReconciliationReport
        fields = "__all__"


class InvoiceViewSet(viewsets.ReadOnlyModelViewSet):
    """
    GET /api/v1/payments/invoices/
    """

    serializer_class = InvoiceSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.role == "ADMIN":
            return Invoice.objects.all()

        if user.role == "STAFF":
            if hasattr(user, "staff_profile") and user.staff_profile.can_record_payments:
                return Invoice.objects.filter(student__branch=user.staff_profile.branch)
            return Invoice.objects.none()

        students = scope_students(StudentProfile.objects.all(), user)
        return Invoice.objects.filter(student__in=students)


class PaymentViewSet(viewsets.GenericViewSet):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = PaymentSerializer
    queryset = Payment.objects.all()

    def get_queryset(self):
        user = self.request.user
        if user.role == "ADMIN":
            return Payment.objects.all()
        if user.role == "STAFF":
            return Payment.objects.none()
        students = scope_students(StudentProfile.objects.all(), user)
        return Payment.objects.filter(student__in=students)

    @action(detail=False, methods=["post"], url_path="orders")
    def create_order(self, request):
        invoice_ids = request.data.get("invoice_ids")
        student_id = request.data.get("student_id")
        amount_paise = request.data.get("amount_paise", None)

        if not student_id:
            return Response({"error": "student_id is required"}, status=400)
        if not invoice_ids:
            return Response({"error": "invoice_ids are required"}, status=400)

        student = StudentProfile.objects.filter(id=student_id).first()
        if not student or not can_create_online_payment_order(request.user, student):
            return Response({"error": "Invalid student"}, status=403)

        try:
            payment = create_payment_order(
                student,
                invoice_ids,
                amount_paise=amount_paise,
            )
            return Response(
                {
                    "id": payment.id,
                    "razorpay_order_id": payment.razorpay_order_id,
                    "amount_paise": payment.amount_paise,
                    "status": payment.status,
                    "key_id": settings.RAZORPAY_KEY_ID,
                }
            )
        except ValueError as e:
            return Response({"error": str(e)}, status=400)

    @action(detail=False, methods=["post"], url_path="orders/confirm")
    def confirm_order(self, request):
        razorpay_order_id = request.data.get("razorpay_order_id")
        razorpay_payment_id = request.data.get("razorpay_payment_id")
        razorpay_signature = request.data.get("razorpay_signature")

        if not all([razorpay_order_id, razorpay_payment_id, razorpay_signature]):
            return Response({"error": "Missing signature parameters"}, status=400)

        payment = Payment.objects.filter(razorpay_order_id=razorpay_order_id).first()
        if not payment or not can_access_payment(request.user, payment):
            return Response({"error": "Not found"}, status=404)

        gateway = get_gateway()
        if gateway.verify_checkout_signature(
            razorpay_order_id, razorpay_payment_id, razorpay_signature
        ):
            return Response({"status": "Signature verified. Waiting for webhook."})
        return Response({"error": "Invalid signature"}, status=400)

    @action(detail=True, methods=["get"])
    def status(self, request, pk=None):
        payment = self.get_object()
        return Response(
            {
                "id": payment.id,
                "status": payment.status,
                "is_amount_mismatch": payment.is_amount_mismatch,
            }
        )

    @action(detail=True, methods=["post"], permission_classes=[IsAdmin], url_path="refund")
    def refund(self, request, pk=None):
        payment = self.get_object()
        amount_paise = request.data.get("amount_paise")
        idempotency_key = request.data.get("idempotency_key")
        reason = request.data.get("reason", "")

        if amount_paise is None:
            amount_paise = payment.amount_paise - payment.refunded_paise
        if not idempotency_key:
            return Response({"error": "idempotency_key is required"}, status=400)

        try:
            refund = refund_payment(
                payment,
                int(amount_paise),
                request.user,
                idempotency_key=idempotency_key,
                reason=reason,
            )
            payment.refresh_from_db()
            return Response(
                {
                    "id": str(refund.id),
                    "amount_paise": refund.amount_paise,
                    "payment_status": payment.status,
                    "refunded_paise": payment.refunded_paise,
                }
            )
        except ValueError as e:
            return Response({"error": str(e)}, status=400)

    @action(detail=False, methods=["get", "post"], permission_classes=[IsAdmin], url_path="reconciliation")
    def reconciliation(self, request):
        if request.method == "GET":
            qs = ReconciliationReport.objects.all()[:50]
            return Response(ReconciliationReportSerializer(qs, many=True).data)

        report_date = request.data.get("report_date")
        d = date.fromisoformat(report_date) if report_date else None
        report = run_daily_reconciliation(report_date=d)
        return Response(ReconciliationReportSerializer(report).data, status=201)

    @action(detail=False, methods=["get"], url_path="statements")
    def statements(self, request):
        student_id = request.query_params.get("student_id")
        date_from = request.query_params.get("from")
        date_to = request.query_params.get("to")
        if not student_id or not date_from or not date_to:
            return Response(
                {"error": "student_id, from, and to are required (YYYY-MM-DD)"},
                status=400,
            )

        students = scope_students(StudentProfile.objects.all(), request.user)
        if request.user.role == "ADMIN":
            students = StudentProfile.objects.all()
        student = students.filter(id=student_id).first()
        if not student:
            return Response({"error": "Not found"}, status=404)

        try:
            d_from = date.fromisoformat(date_from)
            d_to = date.fromisoformat(date_to)
        except ValueError:
            return Response({"error": "Invalid date"}, status=400)

        pdf = build_fee_statement(student, d_from, d_to)
        resp = HttpResponse(pdf, content_type="application/pdf")
        resp["Content-Disposition"] = (
            f'attachment; filename="statement_{student.student_id}.pdf"'
        )
        return resp


@csrf_exempt
@extend_schema(exclude=True)
@api_view(["POST"])
@permission_classes([permissions.AllowAny])
def razorpay_webhook(request):
    from django.conf import settings

    if not settings.RAZORPAY_WEBHOOK_SECRET:
        return Response({"error": "Webhook not configured"}, status=503)

    signature = request.headers.get("X-Razorpay-Signature")
    if not signature:
        return Response({"error": "Missing signature"}, status=400)

    try:
        handle_payment_webhook(request.body, signature)
        return Response({"status": "ok"})
    except ValueError as e:
        return Response({"error": str(e)}, status=400)
    except Exception:
        import logging

        logging.getLogger(__name__).exception("Webhook failed")
        return Response({"error": "Internal server error"}, status=500)
