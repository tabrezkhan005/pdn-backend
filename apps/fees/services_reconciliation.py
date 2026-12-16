"""Daily payment reconciliation against the gateway."""

from datetime import datetime, time, timedelta

from django.utils import timezone

from .gateways import get_gateway
from .models import Payment, PaymentEvent, ReconciliationReport
from .services_payments import apply_captured_payment_from_gateway


def run_daily_reconciliation(report_date=None):
    """
    Compare local CAPTURED/CREATED online payments with gateway captures for the day.
    Records missed captures via the same idempotent capture path.
    """
    if report_date is None:
        report_date = timezone.localdate() - timedelta(days=1)

    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(report_date, time.min), tz)
    end = timezone.make_aware(datetime.combine(report_date, time.max), tz)
    from_ts = int(start.timestamp())
    to_ts = int(end.timestamp())

    gateway = get_gateway()
    gateway_payments = gateway.list_captured_payments(from_ts, to_ts)
    gateway_by_order = {
        p.get("order_id"): p for p in gateway_payments if p.get("order_id")
    }
    gateway_by_id = {p.get("id"): p for p in gateway_payments if p.get("id")}

    local_qs = Payment.objects.filter(
        method=Payment.Method.ONLINE,
        created_at__gte=start,
        created_at__lte=end,
    )

    matched = []
    missing_here = []
    missing_at_gateway = []
    amount_mismatches = []
    recorded = 0

    seen_orders = set()

    for payment in local_qs:
        order_id = payment.razorpay_order_id
        gw = gateway_by_order.get(order_id) if order_id else None
        if gw:
            seen_orders.add(order_id)
            if gw.get("amount") != payment.amount_paise:
                amount_mismatches.append(
                    {
                        "order_id": order_id,
                        "local_amount": payment.amount_paise,
                        "gateway_amount": gw.get("amount"),
                        "payment_id": str(payment.id),
                    }
                )
            else:
                matched.append(str(payment.id))
                if payment.status == Payment.Status.CREATED and gw.get("status") == "captured":
                    apply_captured_payment_from_gateway(
                        payment,
                        gw,
                        source=PaymentEvent.Source.RECONCILIATION,
                        event_id=f"recon_{gw.get('id')}",
                    )
                    recorded += 1
        elif payment.status == Payment.Status.CAPTURED and payment.razorpay_payment_id:
            if payment.razorpay_payment_id not in gateway_by_id:
                missing_at_gateway.append(
                    {
                        "payment_id": str(payment.id),
                        "order_id": order_id,
                        "razorpay_payment_id": payment.razorpay_payment_id,
                    }
                )
        elif payment.status == Payment.Status.CREATED:
            missing_at_gateway.append(
                {
                    "payment_id": str(payment.id),
                    "order_id": order_id,
                    "status": payment.status,
                }
            )

    for order_id, gw in gateway_by_order.items():
        if order_id in seen_orders:
            continue
        local = Payment.objects.filter(razorpay_order_id=order_id).first()
        if not local:
            missing_here.append(
                {
                    "order_id": order_id,
                    "gateway_payment_id": gw.get("id"),
                    "amount": gw.get("amount"),
                }
            )
        elif local.status == Payment.Status.CREATED:
            apply_captured_payment_from_gateway(
                local,
                gw,
                source=PaymentEvent.Source.RECONCILIATION,
                event_id=f"recon_{gw.get('id')}",
            )
            recorded += 1
            matched.append(str(local.id))
            if order_id in {m.get("order_id") for m in missing_here}:
                missing_here = [m for m in missing_here if m.get("order_id") != order_id]

    report = ReconciliationReport.objects.create(
        report_date=report_date,
        matched_count=len(set(matched)),
        missing_here=missing_here,
        missing_at_gateway=missing_at_gateway,
        amount_mismatches=amount_mismatches,
        recorded_missed_count=recorded,
    )
    return report
