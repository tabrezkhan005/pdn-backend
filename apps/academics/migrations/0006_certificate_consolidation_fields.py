# STAGE 4: consolidate certificate fields onto academics.Certificate

import uuid

from django.db import migrations, models


def backfill_certificate_fields(apps, schema_editor):
    Certificate = apps.get_model("academics", "Certificate")
    for cert in Certificate.objects.all():
        if not cert.verification_token:
            cert.verification_token = str(uuid.uuid4())
        if not cert.certificate_number:
            cert.certificate_number = f"PDN-LEGACY-{str(cert.id).replace('-', '')[:10].upper()}"
        if not cert.status:
            cert.status = "ISSUED"
        cert.save(update_fields=["verification_token", "certificate_number", "status"])


class Migration(migrations.Migration):

    dependencies = [
        ("academics", "0005_certificate"),
    ]

    operations = [
        migrations.AddField(
            model_name="certificate",
            name="certificate_number",
            field=models.CharField(blank=True, default="", max_length=32),
        ),
        migrations.AddField(
            model_name="certificate",
            name="verification_token",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
        migrations.AddField(
            model_name="certificate",
            name="status",
            field=models.CharField(
                choices=[("ISSUED", "Issued"), ("REVOKED", "Revoked")],
                default="ISSUED",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="certificate",
            name="revoked_reason",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.RunPython(backfill_certificate_fields, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="certificate",
            name="certificate_number",
            field=models.CharField(max_length=32, unique=True),
        ),
        migrations.AlterField(
            model_name="certificate",
            name="verification_token",
            field=models.CharField(db_index=True, max_length=64, unique=True),
        ),
    ]
