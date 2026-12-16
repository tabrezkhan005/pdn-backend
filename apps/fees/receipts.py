from django.core.exceptions import ObjectDoesNotExist
from django.core.files.base import ContentFile
from django.db import transaction
from django.template.loader import render_to_string
from weasyprint import HTML

from .models import Receipt


def generate_receipt_pdf(payment):
    """
    Generates a PDF receipt for a successful payment.
    OneToOne: a second call for the same payment returns the existing receipt.
    """
    try:
        return payment.receipt
    except ObjectDoesNotExist:
        pass

    with transaction.atomic():
        receipt, created = Receipt.objects.get_or_create(
            payment=payment,
            defaults={
                "student": payment.student,
                "amount_paise": payment.amount_paise,
            },
        )
        if not created:
            return receipt

        allocations = payment.allocations.select_related("invoice").all()
        context = {
            "receipt": receipt,
            "payment": payment,
            "student": payment.student,
            "guardian": getattr(payment.student, "guardian", None),
            "allocations": allocations,
        }

        html_string = render_to_string("fees/receipt.html", context)
        pdf_bytes = HTML(string=html_string).write_pdf()

        filename = f"Receipt_{receipt.receipt_number.replace('/', '_')}.pdf"
        receipt.pdf_file.save(filename, ContentFile(pdf_bytes), save=True)

        def _notify():
            guardian = getattr(payment.student, "guardian", None)
            if guardian and guardian.user:
                from apps.communications.models import Message
                from apps.communications.services import notify

                notify(
                    event_key="fee_receipt_generated",
                    recipient=guardian.user,
                    student=payment.student,
                    variables={
                        "1": str(receipt.receipt_number),
                        "2": str(receipt.amount_paise / 100),
                        "3": receipt.pdf_file.url if receipt.pdf_file else "",
                    },
                    category=Message.Category.TRANSACTIONAL,
                    idempotency_key=f"receipt_issue_{receipt.id}",
                )

        transaction.on_commit(_notify)
        return receipt
