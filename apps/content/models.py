from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from common.media import sanitize_new_image_on_instance
from common.models import SoftDeleteModel, TimeStampedModel

from .publishing import (
    event_publish_errors,
    gallery_item_publish_errors,
    testimonial_publish_errors,
)


class ConsentMediaFields(models.Model):
    """Shared consent / alt-text fields for media that may depict minors."""

    contains_minors = models.BooleanField(
        default=True,
        help_text="Assume minors are depicted unless staff explicitly confirm otherwise.",
    )
    consent_confirmed = models.BooleanField(
        default=False,
        help_text="Guardian (or rights-holder) consent has been recorded.",
    )
    consent_note = models.TextField(
        blank=True,
        help_text="Who gave consent and how (e.g. signed form date, WhatsApp message).",
    )
    consent_confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="%(class)s_consent_confirmations",
    )
    consent_confirmed_at = models.DateTimeField(null=True, blank=True)
    alt_text = models.CharField(
        max_length=255,
        blank=True,
        help_text="Required to publish when an image is shown publicly.",
    )
    credit = models.CharField(max_length=255, blank=True, null=True)  # noqa: DJ001

    class Meta:
        abstract = True


class Page(TimeStampedModel):
    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, unique=True)
    content = models.TextField()
    is_published = models.BooleanField(default=False)

    class Meta(TimeStampedModel.Meta):
        ordering = ["title"]

    def __str__(self):
        return self.title


class GalleryCategory(TimeStampedModel):
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, unique=True)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta(TimeStampedModel.Meta):
        ordering = ["display_order", "name"]
        verbose_name_plural = "Gallery categories"

    def __str__(self):
        return self.name


class Event(ConsentMediaFields, TimeStampedModel, SoftDeleteModel):
    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, unique=True)
    description = models.TextField()
    start_date = models.DateTimeField()
    end_date = models.DateTimeField(blank=True, null=True)
    location = models.CharField(max_length=255, blank=True)
    image = models.ImageField(upload_to="events/", blank=True, null=True)
    is_published = models.BooleanField(default=False)

    class Meta(TimeStampedModel.Meta):
        ordering = ["-start_date"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        sanitize_new_image_on_instance(self, "image")
        if self.is_published:
            errors = event_publish_errors(self)
            if errors:
                raise ValidationError({"is_published": errors})
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if self.is_published:
            errors = event_publish_errors(self)
            if errors:
                raise ValidationError({"is_published": errors})


class GalleryItem(ConsentMediaFields, TimeStampedModel):
    title = models.CharField(max_length=255)
    image = models.ImageField(upload_to="gallery/")
    description = models.TextField(blank=True)
    is_published = models.BooleanField(
        default=False,
        help_text="Cannot be True unless consent/alt_text rules pass.",
    )
    display_order = models.PositiveIntegerField(default=0)
    category = models.ForeignKey(
        GalleryCategory,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="items",
    )
    event = models.ForeignKey(
        Event,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="gallery_items",
    )

    class Meta(TimeStampedModel.Meta):
        ordering = ["display_order", "-created_at"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        sanitize_new_image_on_instance(self, "image")
        if self.is_published:
            errors = gallery_item_publish_errors(self)
            if errors:
                raise ValidationError({"is_published": errors})
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if self.is_published:
            errors = gallery_item_publish_errors(self)
            if errors:
                raise ValidationError({"is_published": errors})


class Testimonial(ConsentMediaFields, TimeStampedModel):
    student_name = models.CharField(
        max_length=255,
        help_text="Internal name only — never exposed on the public API.",
    )
    display_name = models.CharField(
        max_length=255,
        blank=True,
        help_text="Guardian-approved public name. Required to publish.",
    )
    course_name = models.CharField(max_length=255, blank=True)
    text = models.TextField()
    video_url = models.URLField(blank=True, help_text="Optional YouTube/Vimeo link")
    image = models.ImageField(upload_to="testimonials/", blank=True, null=True)
    rating = models.PositiveSmallIntegerField(default=5, help_text="Rating out of 5")
    is_published = models.BooleanField(default=False)
    display_order = models.PositiveIntegerField(default=0)

    class Meta(TimeStampedModel.Meta):
        ordering = ["display_order", "-created_at"]

    def __str__(self):
        label = self.display_name or self.student_name
        return f"Testimonial from {label}"

    def save(self, *args, **kwargs):
        sanitize_new_image_on_instance(self, "image")
        if self.is_published:
            errors = testimonial_publish_errors(self)
            if errors:
                raise ValidationError({"is_published": errors})
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if self.is_published:
            errors = testimonial_publish_errors(self)
            if errors:
                raise ValidationError({"is_published": errors})


class Resource(TimeStampedModel):
    """Read-only study material for the mobile app (not LMS lessons)."""

    class Kind(models.TextChoices):
        DOCUMENT = "DOCUMENT", "Document"
        AUDIO = "AUDIO", "Audio"
        VIDEO = "VIDEO", "Video"
        LINK = "LINK", "Link"

    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.DOCUMENT)
    file = models.FileField(upload_to="resources/", blank=True, null=True)
    url = models.URLField(blank=True, help_text="External link, used when no file is uploaded")
    course = models.ForeignKey(
        "academics.Course", on_delete=models.CASCADE, null=True, blank=True, related_name="resources",
        help_text="Leave empty to share with every course",
    )
    level = models.ForeignKey(
        "academics.Level", on_delete=models.CASCADE, null=True, blank=True, related_name="resources"
    )
    branch = models.ForeignKey(
        "academics.Branch", on_delete=models.CASCADE, null=True, blank=True, related_name="resources",
        help_text="Leave empty to share with every branch",
    )
    is_published = models.BooleanField(default=True)
    display_order = models.PositiveIntegerField(default=0)

    class Meta(TimeStampedModel.Meta):
        ordering = ["display_order", "-created_at"]

    def __str__(self):
        return self.title

    def clean(self):
        super().clean()
        if not self.file and not self.url:
            raise ValidationError("Upload a file or provide a URL.")
