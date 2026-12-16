"""
Anonymise unconverted admission enquiries and contact messages past retention.

Usage:
  python manage.py purge_enquiries --dry-run
  python manage.py purge_enquiries --execute
  python manage.py purge_enquiries --days=365 --dry-run

Does not delete rows. ENROLLED enquiries are skipped (student records own that PII).
Do not run --execute against production without an explicit ops decision.
"""

from django.core.management.base import BaseCommand, CommandError

from apps.communications.retention import purge_enquiries_and_contacts


class Command(BaseCommand):
    help = (
        "Anonymise unconverted enquiries and contact messages older than "
        "ENQUIRY_RETENTION_DAYS / CONTACT_RETENTION_DAYS (default 365)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report eligible rows and write AuditLog; change nothing.",
        )
        parser.add_argument(
            "--execute",
            action="store_true",
            help="Anonymise eligible rows and write AuditLog.",
        )
        parser.add_argument(
            "--days",
            type=int,
            default=None,
            help="Override retention window in days (both enquiry and contact).",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        execute = options["execute"]
        if dry_run == execute:
            raise CommandError("Specify exactly one of --dry-run or --execute.")

        result = purge_enquiries_and_contacts(
            dry_run=dry_run,
            days=options["days"],
        )
        mode = "DRY-RUN" if dry_run else "EXECUTE"
        self.stdout.write(
            self.style.SUCCESS(
                f"[{mode}] enquiries_eligible={result['enquiries_eligible']} "
                f"contacts_eligible={result['contacts_eligible']} "
                f"enquiries_anonymized={result['enquiries_anonymized']} "
                f"contacts_anonymized={result['contacts_anonymized']}"
            )
        )
