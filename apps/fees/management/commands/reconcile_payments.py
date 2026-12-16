from datetime import date

from django.core.management.base import BaseCommand

from apps.fees.services_reconciliation import run_daily_reconciliation


class Command(BaseCommand):
    help = "Run daily payment reconciliation against the payment gateway."

    def add_arguments(self, parser):
        parser.add_argument(
            "--date",
            type=str,
            default=None,
            help="Report date YYYY-MM-DD (default: yesterday local)",
        )

    def handle(self, *args, **options):
        report_date = date.fromisoformat(options["date"]) if options["date"] else None
        report = run_daily_reconciliation(report_date=report_date)
        self.stdout.write(
            self.style.SUCCESS(
                f"Reconciliation {report.report_date}: matched={report.matched_count} "
                f"missing_here={len(report.missing_here)} "
                f"missing_gateway={len(report.missing_at_gateway)} "
                f"mismatches={len(report.amount_mismatches)} "
                f"recorded={report.recorded_missed_count}"
            )
        )
