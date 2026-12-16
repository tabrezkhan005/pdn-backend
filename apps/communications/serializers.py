from django.conf import settings
from django.utils import timezone
from rest_framework import serializers

from apps.academics.models import Branch, Course

from .consent import get_client_ip, hash_client_ip
from .demo_bookings import create_demo_booking, validate_preferred_date
from .models import (
    AdmissionEnquiry,
    Broadcast,
    ContactMessage,
    DemoBooking,
    MessageTemplate,
)


def _apply_public_consent(validated_data: dict, request) -> dict:
    """Strip client consent flags; set server-authoritative consent fields."""
    consent = validated_data.pop("consent_given", None)
    if consent is not True:
        raise serializers.ValidationError(
            {"consent_given": "Consent is required to submit this form."}
        )
    validated_data["consent_given"] = True
    validated_data["consent_given_at"] = timezone.now()
    validated_data["consent_text_version"] = getattr(
        settings, "PUBLIC_CONSENT_TEXT_VERSION", "consent-2026-11-30"
    )
    validated_data["privacy_policy_version"] = getattr(
        settings, "PUBLIC_PRIVACY_POLICY_VERSION", "privacy-2026-11-30"
    )
    validated_data["consent_ip_hash"] = hash_client_ip(get_client_ip(request))
    return validated_data


class AdmissionEnquirySerializer(serializers.ModelSerializer):
    # Honeypot — not a model field; bots that fill it are silently dropped.
    website = serializers.CharField(
        required=False, allow_blank=True, write_only=True, default=""
    )
    consent_given = serializers.BooleanField(write_only=True)

    class Meta:
        model = AdmissionEnquiry
        fields = [
            "student_name",
            "parent_name",
            "email",
            "phone",
            "course_interest",
            "message",
            "website",
            "consent_given",
        ]

    def create(self, validated_data):
        if validated_data.pop("website", ""):
            validated_data.pop("consent_given", None)
            return AdmissionEnquiry()
        request = self.context.get("request")
        validated_data = _apply_public_consent(validated_data, request)
        return super().create(validated_data)


class ContactMessageSerializer(serializers.ModelSerializer):
    website = serializers.CharField(
        required=False, allow_blank=True, write_only=True, default=""
    )
    consent_given = serializers.BooleanField(write_only=True)

    class Meta:
        model = ContactMessage
        fields = [
            "name",
            "email",
            "phone",
            "subject",
            "message",
            "website",
            "consent_given",
        ]

    def create(self, validated_data):
        if validated_data.pop("website", ""):
            validated_data.pop("consent_given", None)
            return ContactMessage()
        request = self.context.get("request")
        validated_data = _apply_public_consent(validated_data, request)
        return super().create(validated_data)


class DemoBookingCreateSerializer(serializers.Serializer):
    """Public create-only payload. Response is limited to id + status."""

    student_name = serializers.CharField(max_length=255)
    parent_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    phone = serializers.CharField(max_length=50)
    course = serializers.SlugRelatedField(
        queryset=Course.objects.filter(is_active=True),
        slug_field="slug",
    )
    branch = serializers.SlugRelatedField(
        queryset=Branch.objects.filter(is_active=True),
        slug_field="slug",
        required=False,
        allow_null=True,
    )
    preferred_date = serializers.DateField()
    preferred_time_band = serializers.ChoiceField(choices=DemoBooking.TimeBand.choices)
    alternative_note = serializers.CharField(required=False, allow_blank=True, default="")
    consent_given = serializers.BooleanField(write_only=True)
    website = serializers.CharField(
        required=False, allow_blank=True, write_only=True, default=""
    )

    def validate_preferred_date(self, value):
        try:
            validate_preferred_date(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc
        return value

    def create(self, validated_data):
        if validated_data.pop("website", ""):
            # Honeypot — unsaved stub; view returns 201 without persisting.
            return DemoBooking(status=DemoBooking.Status.REQUESTED)

        request = self.context.get("request")
        consent_fields = _apply_public_consent(
            {"consent_given": validated_data.pop("consent_given")},
            request,
        )
        course = validated_data.pop("course")
        branch = validated_data.pop("branch", None)
        preferred_date = validated_data.pop("preferred_date")
        preferred_time_band = validated_data.pop("preferred_time_band")
        alternative_note = validated_data.pop("alternative_note", "")

        enquiry_data = {
            "student_name": validated_data["student_name"],
            "parent_name": validated_data.get("parent_name", ""),
            "email": validated_data.get("email", ""),
            "phone": validated_data["phone"],
            "course_interest": course.title,
            "message": alternative_note or "",
            **consent_fields,
        }
        return create_demo_booking(
            enquiry_data=enquiry_data,
            course=course,
            branch=branch,
            preferred_date=preferred_date,
            preferred_time_band=preferred_time_band,
            alternative_note=alternative_note,
        )

    def to_representation(self, instance):
        if instance.pk is None:
            return {"id": None, "status": DemoBooking.Status.REQUESTED}
        return {"id": str(instance.pk), "status": instance.status}


class MessageTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = MessageTemplate
        fields = [
            "id",
            "key",
            "channel",
            "category",
            "approval_status",
            "is_active",
            "body_preview",
        ]


class BroadcastSerializer(serializers.ModelSerializer):
    template_key = serializers.CharField(source="template.key", read_only=True)

    class Meta:
        model = Broadcast
        fields = [
            "id",
            "name",
            "template",
            "template_key",
            "audience_filter",
            "status",
            "preview_count",
            "preview_cost_paise",
            "sent_count",
            "failed_count",
            "created_at",
        ]
        read_only_fields = [
            "id",
            "status",
            "preview_count",
            "preview_cost_paise",
            "sent_count",
            "failed_count",
            "created_at",
            "template_key",
        ]
