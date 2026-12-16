"""Fee statement PDF generation."""

from django.core.files.base import ContentFile
from django.template.loader import render_to_string
from weasyprint import HTML

from .models import Invoice, Payment


def build_fee_statement(student, date_from, date_to):
    invoices = Invoice.objects.filter(
        student=student,
        issue_date__gte=date_from,
        issue_date__lte=date_to,
    ).order_by("issue_date")

    payments = Payment.objects.filter(
        student=student,
        captured_at__date__gte=date_from,
        captured_at__date__lte=date_to,
        status__in=[
            Payment.Status.CAPTURED,
            Payment.Status.REFUNDED,
            Payment.Status.PARTIALLY_REFUNDED,
        ],
    ).order_by("captured_at")

    context = {
        "student": student,
        "date_from": date_from,
        "date_to": date_to,
        "invoices": invoices,
        "payments": payments,
        "school_name": "Perin Devi Natyalayam",
    }
    html_string = render_to_string("fees/statement.html", context)
    return HTML(string=html_string).write_pdf()


def fee_statement_as_content_file(student, date_from, date_to):
    pdf = build_fee_statement(student, date_from, date_to)
    filename = f"statement_{student.student_id}_{date_from}_{date_to}.pdf"
    return ContentFile(pdf, name=filename)
