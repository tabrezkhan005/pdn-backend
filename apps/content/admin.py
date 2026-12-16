from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.accounts.services import log_audit_event

from .models import Event, GalleryCategory, GalleryItem, Page, Resource, Testimonial
from .publishing import (
    can_publish_event,
    can_publish_gallery_item,
    can_publish_testimonial,
)


def _can_publish_for_admin(obj) -> bool:
    if isinstance(obj, GalleryItem):
        return can_publish_gallery_item(obj)
    if isinstance(obj, Event):
        return can_publish_event(obj)
    if isinstance(obj, Testimonial):
        return can_publish_testimonial(obj)
    return False


class ConsentMediaAdminMixin:
    """Admin helpers for consent confirmation and unpublish audit."""

    consent_action_prefix = "content"

    readonly_fields_consent = (
        "consent_confirmed_by",
        "consent_confirmed_at",
    )

    @admin.action(description="Confirm media consent (does not publish)")
    def confirm_consent(self, request, queryset):
        now = timezone.now()
        updated = 0
        for obj in queryset:
            before = {
                "consent_confirmed": obj.consent_confirmed,
                "is_published": obj.is_published,
            }
            obj.consent_confirmed = True
            obj.consent_confirmed_by = request.user
            obj.consent_confirmed_at = now
            # Persist consent without forcing publish.
            type(obj).objects.filter(pk=obj.pk).update(
                consent_confirmed=True,
                consent_confirmed_by=request.user,
                consent_confirmed_at=now,
            )
            log_audit_event(
                actor=request.user,
                action=f"{self.consent_action_prefix}.consent_confirmed",
                target=obj,
                before_state=before,
                after_state={
                    "consent_confirmed": True,
                    "is_published": obj.is_published,
                },
            )
            updated += 1
        self.message_user(
            request,
            f"Consent confirmed on {updated} row(s). Publish separately after alt_text/display_name checks.",
            messages.SUCCESS,
        )

    @admin.action(description="Publish selected (refuses rows that fail consent rules)")
    def publish_selected(self, request, queryset):
        """
        Bulk publish only when model publish rules pass.
        Non-compliant minors without consent are refused — never force via update().
        """
        published = 0
        refused = 0
        for obj in queryset:
            if obj.is_published:
                continue
            if not _can_publish_for_admin(obj):
                refused += 1
                continue
            before = {"is_published": False}
            obj.is_published = True
            try:
                obj.full_clean()
                obj.save()
            except ValidationError:
                refused += 1
                continue
            log_audit_event(
                actor=request.user,
                action=f"{self.consent_action_prefix}.published",
                target=obj,
                before_state=before,
                after_state={"is_published": True},
            )
            published += 1
        if refused:
            self.message_user(
                request,
                f"Published {published}; refused {refused} (consent/alt_text/display_name).",
                messages.WARNING,
            )
        else:
            self.message_user(
                request,
                f"Published {published} row(s).",
                messages.SUCCESS,
            )

    @admin.action(description="Unpublish (audit-logged)")
    def unpublish_selected(self, request, queryset):
        updated = 0
        for obj in queryset.filter(is_published=True):
            before = {"is_published": True}
            type(obj).objects.filter(pk=obj.pk).update(is_published=False)
            log_audit_event(
                actor=request.user,
                action=f"{self.consent_action_prefix}.unpublished",
                target=obj,
                before_state=before,
                after_state={"is_published": False},
            )
            updated += 1
        self.message_user(request, f"Unpublished {updated} row(s).", messages.WARNING)

    def save_model(self, request, obj, form, change):
        try:
            obj.full_clean()
        except ValidationError as exc:
            raise ValidationError(exc.message_dict if hasattr(exc, "message_dict") else exc) from exc
        was_published = False
        if change and obj.pk:
            try:
                previous = type(obj).objects.get(pk=obj.pk)
                was_published = previous.is_published
            except type(obj).DoesNotExist:
                was_published = False
        super().save_model(request, obj, form, change)
        if was_published and not obj.is_published:
            log_audit_event(
                actor=request.user,
                action=f"{self.consent_action_prefix}.unpublished",
                target=obj,
                before_state={"is_published": True},
                after_state={"is_published": False},
            )


@admin.register(Page)
class PageAdmin(admin.ModelAdmin):
    list_display = ("title", "slug", "is_published", "created_at")
    list_filter = ("is_published",)
    search_fields = ("title", "content")
    prepopulated_fields = {"slug": ("title",)}


@admin.register(GalleryCategory)
class GalleryCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "display_order", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}
    ordering = ("display_order", "name")


@admin.register(Event)
class EventAdmin(ConsentMediaAdminMixin, admin.ModelAdmin):
    consent_action_prefix = "event"
    list_display = (
        "title",
        "start_date",
        "is_published",
        "contains_minors",
        "consent_confirmed",
        "has_image",
    )
    list_filter = ("is_published", "contains_minors", "consent_confirmed", "start_date")
    search_fields = ("title", "description", "location")
    prepopulated_fields = {"slug": ("title",)}
    ordering = ("-start_date",)
    actions = ("confirm_consent", "publish_selected", "unpublish_selected")
    readonly_fields = ConsentMediaAdminMixin.readonly_fields_consent

    @admin.display(boolean=True, description="Image")
    def has_image(self, obj):
        return bool(obj.image)

    def save_model(self, request, obj, form, change):
        if obj.is_published and not can_publish_event(obj):
            raise ValidationError(
                "Cannot publish this event: cover image fails consent/alt_text rules."
            )
        super().save_model(request, obj, form, change)


@admin.register(GalleryItem)
class GalleryItemAdmin(ConsentMediaAdminMixin, admin.ModelAdmin):
    consent_action_prefix = "gallery"
    list_display = (
        "title",
        "category",
        "is_published",
        "contains_minors",
        "consent_confirmed",
        "display_order",
        "created_at",
    )
    list_filter = (
        "is_published",
        "contains_minors",
        "consent_confirmed",
        "category",
    )
    search_fields = ("title", "description", "alt_text", "consent_note")
    ordering = ("display_order", "-created_at")
    autocomplete_fields = ("category", "event")
    actions = ("confirm_consent", "publish_selected", "unpublish_selected")
    readonly_fields = ConsentMediaAdminMixin.readonly_fields_consent

    def save_model(self, request, obj, form, change):
        if obj.is_published and not can_publish_gallery_item(obj):
            raise ValidationError(
                "Cannot publish this gallery item without consent confirmation and alt_text."
            )
        super().save_model(request, obj, form, change)


@admin.register(Testimonial)
class TestimonialAdmin(ConsentMediaAdminMixin, admin.ModelAdmin):
    consent_action_prefix = "testimonial"
    list_display = (
        "student_name",
        "display_name",
        "course_name",
        "rating",
        "is_published",
        "consent_confirmed",
        "display_order",
    )
    list_filter = ("is_published", "contains_minors", "consent_confirmed", "rating")
    search_fields = ("student_name", "display_name", "course_name", "text", "consent_note")
    ordering = ("display_order", "-created_at")
    actions = ("confirm_consent", "publish_selected", "unpublish_selected")
    readonly_fields = ConsentMediaAdminMixin.readonly_fields_consent

    def save_model(self, request, obj, form, change):
        if obj.is_published and not can_publish_testimonial(obj):
            raise ValidationError(
                "Cannot publish without guardian-approved display_name, consent, "
                "and alt_text when an image is present."
            )
        super().save_model(request, obj, form, change)


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "course", "level", "branch", "is_published", "display_order")
    list_filter = ("kind", "is_published", "course", "branch")
    search_fields = ("title", "description")
