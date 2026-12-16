"""STAGE 1: gallery consent, public filters, EXIF strip, migration unpublish."""

from __future__ import annotations

import csv
from io import BytesIO

import pytest
from django.contrib.admin.sites import AdminSite
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image
from PIL.ExifTags import GPS, IFD, Base
from PIL.TiffImagePlugin import IFDRational
from rest_framework.test import APIClient

from apps.accounts.models import AuditLog, User
from apps.content.admin import GalleryItemAdmin, TestimonialAdmin
from apps.content.models import Event, GalleryCategory, GalleryItem, Testimonial
from apps.content.publishing import (
    restore_published_from_report,
    unpublish_noncompliant_rows,
)
from apps.content.serializers import (
    PUBLIC_GALLERY_FIELDS,
    PUBLIC_TESTIMONIAL_FIELDS,
    GalleryItemSerializer,
    TestimonialSerializer,
)
from common.media import image_has_gps_exif, sanitize_image_file


def _plain_jpeg(name: str = "photo.jpg", size=(80, 60), color=(10, 20, 30)) -> SimpleUploadedFile:
    buf = BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/jpeg")


def _jpeg_with_gps(name: str = "gps.jpg") -> SimpleUploadedFile:
    img = Image.new("RGB", (64, 64), (200, 50, 50))
    exif = Image.Exif()
    exif[Base.Make] = "PDNTestCamera"
    gps = exif.get_ifd(IFD.GPSInfo)
    gps[GPS.GPSVersionID] = b"\x02\x02\x00\x00"
    gps[GPS.GPSLatitudeRef] = "N"
    gps[GPS.GPSLatitude] = (
        IFDRational(37, 1),
        IFDRational(46, 1),
        IFDRational(0, 1),
    )
    gps[GPS.GPSLongitudeRef] = "E"
    gps[GPS.GPSLongitude] = (
        IFDRational(122, 1),
        IFDRational(25, 1),
        IFDRational(0, 1),
    )

    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    data = buf.getvalue()
    assert image_has_gps_exif(BytesIO(data)), "test fixture must contain GPS EXIF"
    return SimpleUploadedFile(name, data, content_type="image/jpeg")


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def category(db):
    return GalleryCategory.objects.create(name="Performances", slug="performances", display_order=1)


@pytest.fixture
def event(db):
    return Event.objects.create(
        title="Annual Day",
        slug="annual-day",
        description="Show",
        start_date=timezone.now(),
        is_published=True,
    )


@pytest.mark.django_db
def test_cannot_publish_gallery_item_without_consent():
    item = GalleryItem(
        title="Kids class",
        image=_plain_jpeg(),
        is_published=True,
        contains_minors=True,
        consent_confirmed=False,
        alt_text="Students practicing",
    )
    with pytest.raises(ValidationError):
        item.full_clean()
    with pytest.raises(ValidationError):
        item.save()


@pytest.mark.django_db
def test_cannot_publish_gallery_item_without_alt_text():
    item = GalleryItem(
        title="Kids class",
        image=_plain_jpeg(),
        is_published=True,
        contains_minors=True,
        consent_confirmed=True,
        alt_text="",
    )
    with pytest.raises(ValidationError):
        item.save()


@pytest.mark.django_db
def test_publish_gallery_item_when_compliant():
    item = GalleryItem(
        title="Kids class",
        image=_plain_jpeg(),
        is_published=True,
        contains_minors=True,
        consent_confirmed=True,
        alt_text="Students practicing arangetram",
    )
    item.save()
    item.refresh_from_db()
    assert item.is_published is True


@pytest.mark.django_db
def test_public_gallery_never_leaks_unconfirmed_even_if_db_flag_set(api, category, event):
    bad = GalleryItem.objects.create(
        title="Leak candidate",
        image=_plain_jpeg("leak.jpg"),
        is_published=False,
        contains_minors=True,
        consent_confirmed=False,
        alt_text="",
        category=category,
        event=event,
    )
    # Bypass model.save publish guard.
    GalleryItem.objects.filter(pk=bad.pk).update(is_published=True)

    good = GalleryItem.objects.create(
        title="Safe item",
        image=_plain_jpeg("safe.jpg"),
        is_published=True,
        contains_minors=True,
        consent_confirmed=True,
        alt_text="Safe photo of stage",
        category=category,
        event=event,
    )

    response = api.get("/api/v1/content/gallery/")
    assert response.status_code == 200
    payload = response.json()
    results = payload["results"] if isinstance(payload, dict) and "results" in payload else payload
    ids = {str(row["id"]) for row in results}
    assert str(good.id) in ids
    assert str(bad.id) not in ids


@pytest.mark.django_db
def test_gallery_filter_by_category_and_event(api, category, event):
    other_cat = GalleryCategory.objects.create(name="Other", slug="other")
    GalleryItem.objects.create(
        title="In filter",
        image=_plain_jpeg("a.jpg"),
        is_published=True,
        contains_minors=False,
        consent_confirmed=False,
        alt_text="Adult recital",
        category=category,
        event=event,
        display_order=1,
    )
    GalleryItem.objects.create(
        title="Out of filter",
        image=_plain_jpeg("b.jpg"),
        is_published=True,
        contains_minors=False,
        alt_text="Other",
        category=other_cat,
        display_order=2,
    )

    response = api.get("/api/v1/content/gallery/", {"category": "performances", "event": "annual-day"})
    assert response.status_code == 200
    payload = response.json()
    results = payload["results"] if isinstance(payload, dict) and "results" in payload else payload
    assert len(results) == 1
    assert results[0]["title"] == "In filter"
    assert results[0]["category"]["slug"] == "performances"
    assert results[0]["event"] == "annual-day"
    assert set(results[0].keys()) == set(PUBLIC_GALLERY_FIELDS)


@pytest.mark.django_db
def test_gallery_categories_endpoint(api, category):
    GalleryCategory.objects.create(name="Hidden", slug="hidden", is_active=False)
    response = api.get("/api/v1/content/gallery-categories/")
    assert response.status_code == 200
    payload = response.json()
    results = payload["results"] if isinstance(payload, dict) and "results" in payload else payload
    slugs = {row["slug"] for row in results}
    assert "performances" in slugs
    assert "hidden" not in slugs


@pytest.mark.django_db
def test_testimonial_public_field_list_omits_student_name(api):
    assert "student_name" not in PUBLIC_TESTIMONIAL_FIELDS
    assert TestimonialSerializer.Meta.fields == list(PUBLIC_TESTIMONIAL_FIELDS)

    Testimonial.objects.create(
        student_name="Real Child Name",
        display_name="A. S.",
        text="Wonderful teachers",
        is_published=True,
        contains_minors=True,
        consent_confirmed=True,
        alt_text="",
    )
    response = api.get("/api/v1/content/testimonials/")
    assert response.status_code == 200
    payload = response.json()
    results = payload["results"] if isinstance(payload, dict) and "results" in payload else payload
    assert len(results) == 1
    assert set(results[0].keys()) == set(PUBLIC_TESTIMONIAL_FIELDS)
    assert results[0]["display_name"] == "A. S."
    assert "student_name" not in results[0]
    assert "Real Child Name" not in response.content.decode()


@pytest.mark.django_db
def test_testimonial_without_display_name_not_public_even_if_flagged(api):
    t = Testimonial.objects.create(
        student_name="Secret",
        display_name="",
        text="text",
        is_published=False,
        consent_confirmed=True,
    )
    Testimonial.objects.filter(pk=t.pk).update(is_published=True)
    response = api.get("/api/v1/content/testimonials/")
    payload = response.json()
    results = payload["results"] if isinstance(payload, dict) and "results" in payload else payload
    assert results == []


@pytest.mark.django_db
def test_event_with_image_requires_consent_to_publish():
    event = Event(
        title="With photo",
        slug="with-photo",
        description="d",
        start_date=timezone.now(),
        image=_plain_jpeg("cover.jpg"),
        is_published=True,
        contains_minors=True,
        consent_confirmed=False,
        alt_text="Cover",
    )
    with pytest.raises(ValidationError):
        event.save()


@pytest.mark.django_db
def test_event_without_image_can_publish_without_media_consent(api):
    Event.objects.create(
        title="No photo",
        slug="no-photo",
        description="d",
        start_date=timezone.now(),
        is_published=True,
        contains_minors=True,
        consent_confirmed=False,
    )
    response = api.get("/api/v1/content/events/")
    payload = response.json()
    results = payload["results"] if isinstance(payload, dict) and "results" in payload else payload
    assert any(row["slug"] == "no-photo" for row in results)


@pytest.mark.django_db
def test_admin_cannot_bypass_publish_rules(rf):
    site = AdminSite()
    admin = GalleryItemAdmin(GalleryItem, site)
    request = rf.post("/admin/")
    request.user = User.objects.create_superuser(
        username="admin", email="a@example.com", password="x"
    )
    obj = GalleryItem(
        title="Blocked",
        image=_plain_jpeg(),
        is_published=True,
        contains_minors=True,
        consent_confirmed=False,
        alt_text="x",
    )
    with pytest.raises(ValidationError):
        admin.save_model(request, obj, form=None, change=False)


@pytest.mark.django_db
def test_admin_confirm_consent_writes_audit_log(rf, monkeypatch):
    site = AdminSite()
    admin = TestimonialAdmin(Testimonial, site)
    monkeypatch.setattr(admin, "message_user", lambda *args, **kwargs: None)
    user = User.objects.create_superuser(username="admin2", email="b@example.com", password="x")
    request = rf.post("/admin/")
    request.user = user
    t = Testimonial.objects.create(
        student_name="Child",
        display_name="",
        text="nice",
        is_published=False,
        consent_confirmed=False,
    )
    admin.confirm_consent(request, Testimonial.objects.filter(pk=t.pk))
    t.refresh_from_db()
    assert t.consent_confirmed is True
    assert t.consent_confirmed_by_id == user.id
    assert AuditLog.objects.filter(action="testimonial.consent_confirmed").exists()


@pytest.mark.django_db
def test_unpublish_helper_writes_csv_and_is_reversible(tmp_path):
    report = tmp_path / "consent_unpublish_stage1.csv"
    g = GalleryItem.objects.create(
        title="Needs consent",
        image=_plain_jpeg("g.jpg"),
        is_published=False,
        contains_minors=True,
        consent_confirmed=False,
        alt_text="",
    )
    GalleryItem.objects.filter(pk=g.pk).update(is_published=True)

    t = Testimonial.objects.create(
        student_name="Should Not Appear In CSV",
        display_name="",
        text="x",
        is_published=False,
    )
    Testimonial.objects.filter(pk=t.pk).update(is_published=True)

    # Compliant published item must remain published; display_name not backfilled.
    ok = Testimonial.objects.create(
        student_name="Internal",
        display_name="Public Initials",
        text="ok",
        is_published=True,
        contains_minors=True,
        consent_confirmed=True,
    )

    counts = unpublish_noncompliant_rows(report_path=report)
    assert counts["GalleryItem"] == 1
    assert counts["Testimonial"] == 1
    g.refresh_from_db()
    t.refresh_from_db()
    ok.refresh_from_db()
    assert g.is_published is False
    assert t.is_published is False
    assert ok.is_published is True
    assert ok.display_name == "Public Initials"
    assert t.display_name == ""

    with report.open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 2
    by_model = {row["model"]: row for row in rows}
    assert by_model["GalleryItem"]["title"] == "Needs consent"
    assert by_model["Testimonial"]["title"] == ""
    assert "Should Not Appear In CSV" not in report.read_text(encoding="utf-8")

    restore_published_from_report(report_path=report)
    g.refresh_from_db()
    t.refresh_from_db()
    assert g.is_published is True
    assert t.is_published is True


@pytest.mark.django_db
def test_sanitize_strips_gps_exif():
    uploaded = _jpeg_with_gps()
    assert image_has_gps_exif(uploaded)
    uploaded.seek(0)
    cleaned = sanitize_image_file(uploaded)
    assert cleaned is not None
    assert image_has_gps_exif(cleaned) is False


@pytest.mark.django_db
def test_gallery_item_save_strips_gps_exif():
    item = GalleryItem(
        title="GPS upload",
        image=_jpeg_with_gps("gallery-gps.jpg"),
        is_published=False,
        alt_text="practice",
        consent_confirmed=True,
    )
    item.save()
    item.image.open("rb")
    try:
        assert image_has_gps_exif(item.image) is False
    finally:
        item.image.close()


@pytest.mark.django_db
def test_image_rejects_oversized_dimensions(settings):
    settings.MEDIA_IMAGE_MAX_DIMENSION = 50
    big = _plain_jpeg(size=(80, 80))
    with pytest.raises(ValidationError):
        sanitize_image_file(big)


@pytest.mark.django_db
def test_gallery_serializer_field_list_stable():
    assert GalleryItemSerializer.Meta.fields == list(PUBLIC_GALLERY_FIELDS)
