import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="DemoOutboxEntry",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("EMAIL", "Email"),
                            ("WHATSAPP", "WhatsApp"),
                            ("OTP", "OTP"),
                        ],
                        db_index=True,
                        max_length=20,
                    ),
                ),
                ("template_key", models.CharField(blank=True, max_length=100)),
                ("recipient_masked", models.CharField(max_length=255)),
                ("status", models.CharField(default="SENT", max_length=40)),
                ("body_preview", models.TextField(blank=True)),
                ("otp_code", models.CharField(blank=True, max_length=12)),
            ],
            options={
                "ordering": ["-created_at"],
                "indexes": [
                    models.Index(
                        fields=["-created_at", "kind"],
                        name="demo_demoou_created_2dc503_idx",
                    ),
                ],
            },
        ),
    ]
