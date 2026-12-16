"""
Publish eligibility for public content that may depict minors.

Defense in depth: model/admin refuse invalid publishes; public querysets
also exclude non-compliant rows even if is_published was forced in the DB.
"""

from __future__ import annotations

import csv
from pathlib import Path

from django.conf import settings
from django.db.models import Q, QuerySet


def _nonempty(value: str | None) -> bool:
    return bool((value or "").strip())


def gallery_item_publish_errors(item) -> list[str]:
    errors: list[str] = []
    if not _nonempty(getattr(item, "alt_text", "")):
        errors.append("alt_text is required to publish.")
    if getattr(item, "contains_minors", True) and not getattr(item, "consent_confirmed", False):
        errors.append("consent_confirmed is required when contains_minors is True.")
    return errors


def event_publish_errors(event) -> list[str]:
    """Cover-image consent rules apply only when an image is present."""
    if not getattr(event, "image", None):
        return []
    errors: list[str] = []
    if not _nonempty(getattr(event, "alt_text", "")):
        errors.append("alt_text is required to publish an event with a cover image.")
    if getattr(event, "contains_minors", True) and not getattr(event, "consent_confirmed", False):
        errors.append("consent_confirmed is required when the cover image contains_minors.")
    return errors


def testimonial_publish_errors(testimonial) -> list[str]:
    errors: list[str] = []
    if not _nonempty(getattr(testimonial, "display_name", "")):
        errors.append("display_name (guardian-approved) is required to publish.")
    if getattr(testimonial, "contains_minors", True) and not getattr(
        testimonial, "consent_confirmed", False
    ):
        errors.append("consent_confirmed is required when contains_minors is True.")
    if getattr(testimonial, "image", None) and not _nonempty(
        getattr(testimonial, "alt_text", "")
    ):
        errors.append("alt_text is required to publish a testimonial with an image.")
    return errors


def can_publish_gallery_item(item) -> bool:
    return not gallery_item_publish_errors(item)


def can_publish_event(event) -> bool:
    return not event_publish_errors(event)


def can_publish_testimonial(testimonial) -> bool:
    return not testimonial_publish_errors(testimonial)


def public_gallery_q() -> Q:
    return (
        Q(is_published=True)
        & ~Q(alt_text="")
        & (Q(contains_minors=False) | Q(consent_confirmed=True))
    )


def public_event_q() -> Q:
    """Published events; cover-image rows must also satisfy media consent."""
    no_image = Q(image="") | Q(image__isnull=True)
    image_ok = (
        ~Q(alt_text="")
        & (Q(contains_minors=False) | Q(consent_confirmed=True))
    )
    return Q(is_published=True) & (no_image | image_ok)


def public_testimonial_q() -> Q:
    base = (
        Q(is_published=True)
        & ~Q(display_name="")
        & (Q(contains_minors=False) | Q(consent_confirmed=True))
    )
    no_image = Q(image="") | Q(image__isnull=True)
    image_ok = ~Q(alt_text="")
    return base & (no_image | image_ok)


def filter_public_gallery(qs: QuerySet | None = None) -> QuerySet:
    from .models import GalleryItem

    qs = GalleryItem.objects.all() if qs is None else qs
    return qs.filter(public_gallery_q()).order_by("display_order", "-created_at")


def filter_public_events(qs: QuerySet | None = None) -> QuerySet:
    from .models import Event

    qs = Event.objects.all() if qs is None else qs
    return qs.filter(public_event_q()).order_by("-start_date")


def filter_public_testimonials(qs: QuerySet | None = None) -> QuerySet:
    from .models import Testimonial

    qs = Testimonial.objects.all() if qs is None else qs
    return qs.filter(public_testimonial_q()).order_by("display_order", "-created_at")


CONSENT_UNPUBLISH_CSV_FIELDS = ("model", "id", "title", "previous_is_published")


def default_consent_unpublish_report_path() -> Path:
    custom = getattr(settings, "CONSENT_UNPUBLISH_REPORT_PATH", None)
    if custom:
        return Path(custom)
    root = getattr(settings, "ROOT_DIR", None)
    if root is None:
        root = Path(settings.BASE_DIR)
    return Path(root) / "docs" / "consent_unpublish_stage1.csv"


def unpublish_noncompliant_rows(*, report_path: Path | None = None) -> dict[str, int]:
    """
    Set is_published=False for published rows that fail consent/publish rules.

    Writes a reversible CSV of affected IDs (no personal names for testimonials).
    Returns counts per model label.
    """
    from .models import Event, GalleryItem, Testimonial

    report_path = report_path or default_consent_unpublish_report_path()
    rows: list[dict[str, str]] = []
    counts = {"GalleryItem": 0, "Event": 0, "Testimonial": 0}

    for item in GalleryItem.objects.filter(is_published=True).iterator():
        if can_publish_gallery_item(item):
            continue
        rows.append(
            {
                "model": "GalleryItem",
                "id": str(item.pk),
                "title": (item.title or "")[:255],
                "previous_is_published": "True",
            }
        )
        GalleryItem.objects.filter(pk=item.pk).update(is_published=False)
        counts["GalleryItem"] += 1

    for event in Event.objects.filter(is_published=True).iterator():
        if can_publish_event(event):
            continue
        rows.append(
            {
                "model": "Event",
                "id": str(event.pk),
                "title": (event.title or "")[:255],
                "previous_is_published": "True",
            }
        )
        Event.objects.filter(pk=event.pk).update(is_published=False)
        counts["Event"] += 1

    for testimonial in Testimonial.objects.filter(is_published=True).iterator():
        if can_publish_testimonial(testimonial):
            continue
        # Never write student_name — leave title blank for school to look up by id.
        rows.append(
            {
                "model": "Testimonial",
                "id": str(testimonial.pk),
                "title": "",
                "previous_is_published": "True",
            }
        )
        Testimonial.objects.filter(pk=testimonial.pk).update(is_published=False)
        counts["Testimonial"] += 1

    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(CONSENT_UNPUBLISH_CSV_FIELDS))
        writer.writeheader()
        writer.writerows(rows)

    return counts


def restore_published_from_report(*, report_path: Path | None = None) -> dict[str, int]:
    """Reverse of unpublish_noncompliant_rows using the CSV."""
    from .models import Event, GalleryItem, Testimonial

    report_path = report_path or default_consent_unpublish_report_path()
    counts = {"GalleryItem": 0, "Event": 0, "Testimonial": 0}
    if not report_path.is_file():
        return counts

    model_map = {
        "GalleryItem": GalleryItem,
        "Event": Event,
        "Testimonial": Testimonial,
    }
    with report_path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            if row.get("previous_is_published") != "True":
                continue
            model = model_map.get(row.get("model", ""))
            if model is None:
                continue
            updated = model.objects.filter(pk=row["id"]).update(is_published=True)
            counts[row["model"]] += updated
    return counts
