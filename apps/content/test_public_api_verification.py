"""STAGE 1 verification: public field locks, consent bypass paths, EXIF on all uploads."""

from __future__ import annotations

from io import BytesIO

import pytest
from django.contrib.admin.sites import AdminSite
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from PIL.ExifTags import GPS, IFD, Base
from PIL.TiffImagePlugin import IFDRational
from rest_framework.test import APIClient

from apps.academics.models import Branch, Course, Faculty
from apps.academics.serializers import (
    PUBLIC_BRANCH_FIELDS,
    PUBLIC_COURSE_FIELDS,
    PUBLIC_FACULTY_FIELDS,
)
from apps.accounts.models import User
from apps.content.admin import GalleryItemAdmin
from apps.content.models import Event, GalleryCategory, GalleryItem, Page, Testimonial
from apps.content.serializers import (
    PUBLIC_CONTENT_FORBIDDEN_FIELDS,
    PUBLIC_EVENT_FIELDS,
    PUBLIC_GALLERY_CATEGORY_FIELDS,
    PUBLIC_GALLERY_FIELDS,
    PUBLIC_PAGE_FIELDS,
    PUBLIC_TESTIMONIAL_FIELDS,
    EventSerializer,
    GalleryCategorySerializer,
    GalleryItemSerializer,
    PageSerializer,
    TestimonialSerializer,
)
from common.media import image_has_gps_exif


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
    assert image_has_gps_exif(BytesIO(data))
    return SimpleUploadedFile(name, data, content_type="image/jpeg")


def _results(payload):
    if isinstance(payload, dict) and "results" in payload:
        return payload["results"]
    return payload


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def category(db):
    return GalleryCategory.objects.create(name="Performances", slug="performances", display_order=1)


# ---------------------------------------------------------------------------
# Serializer Meta locks
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_content_public_serializer_field_lists_locked():
    assert PageSerializer.Meta.fields == list(PUBLIC_PAGE_FIELDS)
    assert GalleryCategorySerializer.Meta.fields == list(PUBLIC_GALLERY_CATEGORY_FIELDS)
    assert EventSerializer.Meta.fields == list(PUBLIC_EVENT_FIELDS)
    assert GalleryItemSerializer.Meta.fields == list(PUBLIC_GALLERY_FIELDS)
    assert TestimonialSerializer.Meta.fields == list(PUBLIC_TESTIMONIAL_FIELDS)
    for locked in (
        PUBLIC_PAGE_FIELDS,
        PUBLIC_GALLERY_CATEGORY_FIELDS,
        PUBLIC_EVENT_FIELDS,
        PUBLIC_GALLERY_FIELDS,
        PUBLIC_TESTIMONIAL_FIELDS,
    ):
        assert PUBLIC_CONTENT_FORBIDDEN_FIELDS.isdisjoint(locked)


# ---------------------------------------------------------------------------
# Anonymous public API field dump + forbidden-key assertions
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_anonymous_public_endpoints_fixed_field_lists(api, category, capsys):
    Page.objects.create(title="About", slug="about", content="Hello", is_published=True)
    Event.objects.create(
        title="Show",
        slug="show",
        description="d",
        start_date=timezone.now(),
        is_published=True,
        contains_minors=False,
    )
    GalleryItem.objects.create(
        title="Safe",
        image=_plain_jpeg("g.jpg"),
        is_published=True,
        contains_minors=True,
        consent_confirmed=True,
        alt_text="Stage photo",
        category=category,
        display_order=1,
    )
    Testimonial.objects.create(
        student_name="Internal Only",
        display_name="A. P.",
        text="Great",
        is_published=True,
        contains_minors=True,
        consent_confirmed=True,
    )
    Course.objects.create(
        title="Kuchipudi",
        slug="kuchipudi",
        description="d",
        short_description="s",
        duration="1y",
        fee_overview="From ₹1,500/month",
        is_active=True,
    )
    Branch.objects.create(
        name="Guntur",
        slug="guntur",
        code="GNT",
        address="Addr",
        phone="+910000000001",
        email="branch@example.com",
        is_active=True,
    )
    Faculty.objects.create(name="Guru A", role="Instructor", bio="bio", is_active=True)

    checks = [
        ("/api/v1/content/pages/", PUBLIC_PAGE_FIELDS),
        ("/api/v1/content/events/", PUBLIC_EVENT_FIELDS),
        ("/api/v1/content/gallery/", PUBLIC_GALLERY_FIELDS),
        ("/api/v1/content/gallery-categories/", PUBLIC_GALLERY_CATEGORY_FIELDS),
        ("/api/v1/content/testimonials/", PUBLIC_TESTIMONIAL_FIELDS),
        ("/api/v1/academics/courses/", PUBLIC_COURSE_FIELDS),
        ("/api/v1/academics/branches/", PUBLIC_BRANCH_FIELDS),
        ("/api/v1/academics/faculty/", PUBLIC_FACULTY_FIELDS),
    ]

    printed = {}
    for path, expected in checks:
        resp = api.get(path)
        assert resp.status_code == 200, path
        rows = _results(resp.json())
        keys = set(rows[0].keys()) if rows else set(expected)
        printed[path] = sorted(keys)
        if rows:
            assert keys == set(expected), f"{path}: {keys ^ set(expected)}"
            leaked = keys & PUBLIC_CONTENT_FORBIDDEN_FIELDS
            # Branch school contact phone/email are intentional public fields.
            if path.endswith("/branches/"):
                leaked -= {"phone", "email"}
            assert not leaked, f"{path} leaked {leaked}"

    # Certificate verify envelope (no student_name by default)
    cert_url = reverse(
        "verify-certificate",
        kwargs={"certificate_id": "00000000-0000-0000-0000-000000000000"},
    )
    cert_resp = api.get(cert_url)
    assert cert_resp.status_code == 200
    cert_keys = sorted(cert_resp.json().keys())
    printed[cert_url] = cert_keys
    assert "student_name" not in cert_resp.json()

    # Enquiry / demo booking create-only: GET must not list PII
    for path in (
        "/api/v1/communications/enquiries/",
        "/api/v1/communications/contact/",
        "/api/v1/communications/demo-bookings/",
    ):
        resp = api.get(path)
        printed[path] = {"status": resp.status_code, "methods": resp.get("Allow", "")}
        assert resp.status_code in (401, 403, 405), path

    # Print raw field names for the verification report.
    for path, keys in printed.items():
        print(f"PUBLIC_FIELDS {path}: {keys}")


# ---------------------------------------------------------------------------
# Consent bypass attempts
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_consent_bypass_via_model_shell_refused():
    item = GalleryItem(
        title="Shell bypass",
        image=_plain_jpeg(),
        is_published=True,
        contains_minors=True,
        consent_confirmed=False,
        alt_text="x",
    )
    with pytest.raises(ValidationError):
        item.save()


@pytest.mark.django_db
def test_consent_bypass_via_admin_save_refused(rf):
    site = AdminSite()
    admin = GalleryItemAdmin(GalleryItem, site)
    request = rf.post("/admin/")
    request.user = User.objects.create_superuser(
        username="admin-bypass", email="ab@example.com", password="x"
    )
    obj = GalleryItem(
        title="Admin bypass",
        image=_plain_jpeg(),
        is_published=True,
        contains_minors=True,
        consent_confirmed=False,
        alt_text="x",
    )
    with pytest.raises(ValidationError):
        admin.save_model(request, obj, form=None, change=False)


@pytest.mark.django_db
def test_consent_bypass_via_api_refused(api):
    # Public gallery is read-only — write attempts must not create a published leak.
    resp = api.post(
        "/api/v1/content/gallery/",
        {
            "title": "API bypass",
            "is_published": True,
            "contains_minors": True,
            "consent_confirmed": False,
            "alt_text": "x",
        },
        format="json",
    )
    assert resp.status_code == 405
    assert GalleryItem.objects.filter(title="API bypass").count() == 0

    admin = User.objects.create_superuser(
        username="api-admin", email="apiadmin@example.com", password="x"
    )
    api.force_authenticate(user=admin)
    resp2 = api.post(
        "/api/v1/content/gallery/",
        {
            "title": "API admin bypass",
            "is_published": True,
            "contains_minors": True,
            "consent_confirmed": False,
            "alt_text": "x",
        },
        format="json",
    )
    assert resp2.status_code == 405
    assert GalleryItem.objects.filter(title="API admin bypass").count() == 0


@pytest.mark.django_db
def test_consent_bypass_via_bulk_admin_action_refused(rf, api, monkeypatch):
    site = AdminSite()
    admin = GalleryItemAdmin(GalleryItem, site)
    monkeypatch.setattr(admin, "message_user", lambda *a, **k: None)
    user = User.objects.create_superuser(
        username="bulk-admin", email="bulk@example.com", password="x"
    )
    request = rf.post("/admin/")
    request.user = user

    bad = GalleryItem.objects.create(
        title="Bulk refuse",
        image=_plain_jpeg("bulk.jpg"),
        is_published=False,
        contains_minors=True,
        consent_confirmed=False,
        alt_text="",
    )
    admin.publish_selected(request, GalleryItem.objects.filter(pk=bad.pk))
    bad.refresh_from_db()
    assert bad.is_published is False

    # Even a raw queryset.update "published" flag must not appear publicly.
    GalleryItem.objects.filter(pk=bad.pk).update(is_published=True)
    resp = api.get("/api/v1/content/gallery/")
    ids = {str(r["id"]) for r in _results(resp.json())}
    assert str(bad.id) not in ids


# ---------------------------------------------------------------------------
# EXIF strip on every public-image upload path
# ---------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    "factory",
    [
        "gallery",
        "event",
        "testimonial",
        "faculty",
    ],
)
def test_exif_stripped_on_all_image_upload_paths(factory):
    uploaded = _jpeg_with_gps(f"{factory}-gps.jpg")
    if factory == "gallery":
        obj = GalleryItem(
            title="GPS gallery",
            image=uploaded,
            is_published=False,
            alt_text="practice",
            consent_confirmed=True,
        )
        field = "image"
    elif factory == "event":
        obj = Event(
            title="GPS event",
            slug="gps-event",
            description="d",
            start_date=timezone.now(),
            image=uploaded,
            is_published=False,
            alt_text="cover",
        )
        field = "image"
    elif factory == "testimonial":
        obj = Testimonial(
            student_name="Internal",
            display_name="A. B.",
            text="nice",
            image=uploaded,
            is_published=False,
            alt_text="portrait",
            consent_confirmed=True,
        )
        field = "image"
    else:
        obj = Faculty(name="Guru GPS", role="Instructor", image=uploaded, is_active=True)
        field = "image"

    obj.save()
    image_field = getattr(obj, field)
    image_field.open("rb")
    try:
        assert image_has_gps_exif(image_field) is False
    finally:
        image_field.close()
