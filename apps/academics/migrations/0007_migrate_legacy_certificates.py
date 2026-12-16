# STAGE 4: import rows from legacy certificates_certificate into academics.Certificate,
# then drop the legacy table. Uses raw SQL so the certificates app can be removed.

import uuid

from django.db import migrations


def migrate_legacy_certificates(apps, schema_editor):
    AcademicsCertificate = apps.get_model("academics", "Certificate")
    StudentProfile = apps.get_model("accounts", "StudentProfile")
    Course = apps.get_model("academics", "Course")

    connection = schema_editor.connection
    with connection.cursor() as cursor:
        tables = set(connection.introspection.table_names())
        if "certificates_certificate" not in tables:
            return

        cursor.execute(
            """
            SELECT verification_code, student_name, course_name, issue_date,
                   grade, pdf_file, is_active
            FROM certificates_certificate
            """
        )
        rows = cursor.fetchall()

    for (
        verification_code,
        student_name,
        course_name,
        issue_date,
        _grade,
        pdf_file,
        is_active,
    ) in rows:
        token = str(verification_code)
        if AcademicsCertificate.objects.filter(verification_token=token).exists():
            continue

        student = StudentProfile.objects.filter(full_name=student_name).first()
        course = Course.objects.filter(title=course_name).first()
        if student is None or course is None:
            continue

        number = f"PDN-IMP-{token.replace('-', '')[:10].upper()}"
        while AcademicsCertificate.objects.filter(certificate_number=number).exists():
            number = f"PDN-IMP-{uuid.uuid4().hex[:10].upper()}"

        AcademicsCertificate.objects.create(
            id=uuid.uuid4(),
            student_id=student.id,
            course_id=course.id,
            certificate_number=number,
            verification_token=token,
            status="ISSUED" if is_active else "REVOKED",
            revoked_reason=""
            if is_active
            else "Imported as revoked from legacy certificates app",
            issue_date=issue_date,
            pdf_file=pdf_file or "",
        )


def drop_legacy_certificates_table(apps, schema_editor):
    connection = schema_editor.connection
    with connection.cursor() as cursor:
        tables = set(connection.introspection.table_names())
        if "certificates_certificate" in tables:
            cursor.execute("DROP TABLE IF EXISTS certificates_certificate CASCADE")


class Migration(migrations.Migration):

    dependencies = [
        ("academics", "0006_certificate_consolidation_fields"),
        ("accounts", "0003_staffprofile_can_record_payments"),
    ]

    operations = [
        migrations.RunPython(migrate_legacy_certificates, migrations.RunPython.noop),
        migrations.RunPython(drop_legacy_certificates_table, migrations.RunPython.noop),
    ]
