from django.db import migrations


def dedupe_receipts(apps, schema_editor):
    Receipt = apps.get_model("fees", "Receipt")
    seen = set()
    for receipt in Receipt.objects.order_by("created_at").iterator():
        pid = str(receipt.payment_id)
        if pid in seen:
            receipt.delete()
        else:
            seen.add(pid)


class Migration(migrations.Migration):
    dependencies = [
        ("fees", "0004_receipt_receiptcounter"),
    ]

    operations = [
        migrations.RunPython(dedupe_receipts, migrations.RunPython.noop),
    ]
