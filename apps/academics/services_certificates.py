import datetime
import uuid

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.template.loader import render_to_string

from apps.accounts.models import StudentProfile, User
from apps.accounts.services import log_audit_event

from .models import Certificate, Course, Level


def _next_certificate_number() -> str:
    year = datetime.date.today().year
    prefix = f"PDN-{year}-"
    existing = (
        Certificate.objects.filter(certificate_number__startswith=prefix)
        .order_by("-certificate_number")
        .values_list("certificate_number", flat=True)
        .first()
    )
    seq = 1
    if existing:
        try:
            seq = int(existing.rsplit("-", 1)[-1]) + 1
        except ValueError:
            seq = Certificate.objects.filter(certificate_number__startswith=prefix).count() + 1
    return f"{prefix}{seq:04d}"


def generate_certificate_pdf(certificate: Certificate) -> ContentFile:
    """
    Generates a PDF for the given certificate using WeasyPrint.
    """
    base_url = settings.FRONTEND_URL
    verification_url = f"{base_url}/verify/{certificate.id}"

    context = {
        "student_name": certificate.student.full_name,
        "course_title": certificate.course.title,
        "level_name": certificate.level.name if certificate.level else None,
        "issue_date": certificate.issue_date.strftime("%B %d, %Y"),
        "certificate_id": str(certificate.id),
        "certificate_number": certificate.certificate_number,
        "verification_url": verification_url,
    }

    html_string = render_to_string("academics/certificate.html", context)

    try:
        from weasyprint import HTML

        pdf_bytes = HTML(string=html_string).write_pdf()
    except Exception:
        # Fallback for dev environment without GTK3
        pdf_bytes = (
            b"%PDF-1.4\n% Dummy PDF for development environment without WeasyPrint dependencies.\n"
        )

    return ContentFile(pdf_bytes, name=f"certificate_{certificate.id}.pdf")


def issue_certificate(student_id, course_id, level_id=None, issuer: User = None) -> Certificate:
    """
    Issues a new certificate to a student, generating the PDF and saving it.
    """
    student = StudentProfile.objects.get(id=student_id)
    course = Course.objects.get(id=course_id)
    level = Level.objects.get(id=level_id) if level_id else None

    with transaction.atomic():
        certificate = Certificate(
            id=uuid.uuid4(),
            student=student,
            course=course,
            level=level,
            certificate_number=_next_certificate_number(),
            verification_token=str(uuid.uuid4()),
            status=Certificate.Status.ISSUED,
            issue_date=datetime.date.today(),
            created_by=issuer,
        )

        pdf_file = generate_certificate_pdf(certificate)
        certificate.pdf_file.save(pdf_file.name, pdf_file, save=False)
        certificate.save()

        log_audit_event(
            actor=issuer,
            action="CERTIFICATE_ISSUED",
            target=certificate,
            after_state={
                "certificate_number": certificate.certificate_number,
                "student_id": str(student.id),
                "course_id": str(course.id),
                "status": certificate.status,
            },
        )

    return certificate


def revoke_certificate(certificate: Certificate, reason: str = "", actor: User = None) -> Certificate:
    """Revoke an issued certificate (status only; PDF retained)."""
    if certificate.status == Certificate.Status.REVOKED:
        return certificate

    before = {"status": certificate.status, "revoked_reason": certificate.revoked_reason}
    certificate.status = Certificate.Status.REVOKED
    certificate.revoked_reason = reason or ""
    certificate.save(update_fields=["status", "revoked_reason", "updated_at"])

    log_audit_event(
        actor=actor,
        action="CERTIFICATE_REVOKED",
        target=certificate,
        before_state=before,
        after_state={"status": certificate.status, "revoked_reason": certificate.revoked_reason},
    )
    return certificate
