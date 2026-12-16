from django.core.management.base import BaseCommand

from apps.demo.guards import assert_demo_commands_allowed
from apps.demo.seed_data import seed_demo_data, wipe_demo_data


class Command(BaseCommand):
    help = (
        "Wipe demo-tagged data only, then re-run seed_demo. "
        "Refuses under production settings."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--wipe-only",
            action="store_true",
            help="Delete demo-tagged rows without reseeding.",
        )

    def handle(self, *args, **options):
        assert_demo_commands_allowed("reset_demo")
        self.stdout.write("Wiping demo-tagged data...")
        counts = wipe_demo_data()
        self.stdout.write(self.style.WARNING(f"Wiped: {counts}"))
        if options["wipe_only"]:
            self.stdout.write(self.style.SUCCESS("Wipe-only complete (no reseed)."))
            return
        self.stdout.write("Reseeding...")
        summary = seed_demo_data(stdout=self.stdout, style=self.style)
        self.stdout.write(self.style.SUCCESS(f"Reset complete: {summary}"))
