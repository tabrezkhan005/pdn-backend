import logging
from datetime import timedelta

from celery import shared_task
from dateutil.relativedelta import relativedelta
from django.utils import timezone

from common.health import record_celery_worker_heartbeat
from common.locks import redis_lock

from .models import FeePlan, Invoice, StudentFeeAssignment
from .services import apply_late_fees, generate_invoices_for_period

logger = logging.getLogger(__name__)


@shared_task
def celery_worker_heartbeat():
    """Beat schedules this; a worker records freshness for /health/celery/."""
    stamp = record_celery_worker_heartbeat()
    return stamp


@shared_task
def generate_recurring_invoices(days_ahead=7):
    """
    Generates invoices for active assignments 'days_ahead' before the period starts.
    Guarded by a Redis lock so overlapping beat/worker runs cannot double-issue.
    """
    with redis_lock("fees:generate_recurring_invoices", ttl_seconds=3500) as acquired:
        if not acquired:
            return "skipped-lock"

        today = timezone.now().date()
        target_date = today + timedelta(days=days_ahead)

        assignments = (
            StudentFeeAssignment.objects.filter(
                status=StudentFeeAssignment.Status.ACTIVE,
                start_date__lte=target_date,
            )
            .exclude(end_date__lt=target_date)
            .select_related("fee_plan", "student", "student__guardian")
        )

        for assignment in assignments:
            plan = assignment.fee_plan
            period_start = target_date.replace(day=1)

            if plan.frequency == FeePlan.Frequency.MONTHLY:
                period_end = period_start + relativedelta(months=1, days=-1)
            elif plan.frequency == FeePlan.Frequency.QUARTERLY:
                period_end = period_start + relativedelta(months=3, days=-1)
            elif plan.frequency == FeePlan.Frequency.ANNUAL:
                period_end = period_start + relativedelta(years=1, days=-1)
            else:
                continue

            due_date = period_start.replace(day=min(plan.due_day_of_period, 28))

            try:
                generate_invoices_for_period(
                    assignment=assignment,
                    period_start=period_start,
                    period_end=period_end,
                    issue_date=today,
                    due_date=due_date,
                )
            except Exception:
                logger.exception(
                    "Failed to generate invoice for assignment %s", assignment.id
                )
        return "ok"


@shared_task
def apply_late_fees_task():
    """
    Marks overdue invoices and applies late fees if grace period has passed.
    Redis-locked against concurrent beat/worker executions.
    """
    with redis_lock("fees:apply_late_fees", ttl_seconds=3500) as acquired:
        if not acquired:
            return "skipped-lock"

        today = timezone.now().date()
        invoices = Invoice.objects.filter(
            status__in=[Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID],
            due_date__lt=today,
        ).select_related("fee_plan")

        for invoice in invoices:
            try:
                apply_late_fees(invoice)
            except Exception:
                logger.exception("Failed to apply late fee to invoice %s", invoice.id)
        return "ok"


@shared_task
def generate_receipt_task(payment_id):
    from .models import Payment
    from .receipts import generate_receipt_pdf

    try:
        payment = Payment.objects.get(id=payment_id)
        generate_receipt_pdf(payment)
    except Exception:
        logger.exception("Failed to generate receipt for payment %s", payment_id)


@shared_task
def run_daily_reconciliation_task(report_date_iso=None):
    from datetime import date

    from .services_reconciliation import run_daily_reconciliation

    with redis_lock("fees:daily_reconciliation", ttl_seconds=3500) as acquired:
        if not acquired:
            return "skipped-lock"

        report_date = date.fromisoformat(report_date_iso) if report_date_iso else None
        report = run_daily_reconciliation(report_date=report_date)
        logger.info(
            "Reconciliation %s matched=%s missing_here=%s recorded=%s",
            report.report_date,
            report.matched_count,
            len(report.missing_here),
            report.recorded_missed_count,
        )
        return str(report.id)
