from rest_framework import serializers

from apps.academics.models import Batch, Branch, ClassSession, Course, Enrollment, Level
from apps.accounts.models import (
    AuditLog,
    GuardianProfile,
    StaffProfile,
    StudentIDCounter,
    StudentProfile,
    User,
)
from apps.attendance.models import Attendance
from apps.communications.models import AdmissionEnquiry, DemoBooking
from apps.content.models import Event, GalleryItem, Page, Resource, Testimonial
from apps.fees.models import FeePlan, Invoice, Payment, Receipt, StudentFeeAssignment


class BranchOpsSerializer(serializers.ModelSerializer):
    class Meta:
        model = Branch
        fields = "__all__"


class CourseOpsSerializer(serializers.ModelSerializer):
    class Meta:
        model = Course
        fields = "__all__"


class LevelOpsSerializer(serializers.ModelSerializer):
    class Meta:
        model = Level
        fields = "__all__"


class BatchOpsSerializer(serializers.ModelSerializer):
    course_title = serializers.CharField(source="course.title", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    teacher_name = serializers.SerializerMethodField()

    class Meta:
        model = Batch
        fields = "__all__"

    def get_teacher_name(self, obj):
        return obj.teacher.user.get_full_name() if obj.teacher_id else ""


class EnrollmentOpsSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    batch_name = serializers.CharField(source="batch.name", read_only=True)

    class Meta:
        model = Enrollment
        fields = "__all__"


class SessionOpsSerializer(serializers.ModelSerializer):
    batch_name = serializers.CharField(source="batch.name", read_only=True)

    class Meta:
        model = ClassSession
        fields = "__all__"


class GuardianOpsSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    full_name = serializers.SerializerMethodField()
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    create_username = serializers.CharField(write_only=True, required=False)
    create_email = serializers.EmailField(write_only=True, required=False)
    create_phone = serializers.CharField(write_only=True, required=False, allow_blank=True)
    first_name = serializers.CharField(required=False, allow_blank=True)
    last_name = serializers.CharField(required=False, allow_blank=True)

    class Meta:
        model = GuardianProfile
        fields = [
            "id",
            "username",
            "email",
            "phone",
            "full_name",
            "relationship_note",
            "address",
            "whatsapp_opt_in",
            "email_opt_in",
            "created_at",
            "password",
            "create_username",
            "create_email",
            "create_phone",
            "first_name",
            "last_name",
        ]
        read_only_fields = ["id", "created_at"]

    def get_full_name(self, obj):
        return obj.user.get_full_name()

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["email"] = instance.user.email
        data["phone"] = instance.user.phone
        data["first_name"] = instance.user.first_name
        data["last_name"] = instance.user.last_name
        return data

    def update(self, instance, validated_data):
        user = instance.user
        email = validated_data.pop("email", None)
        phone = validated_data.pop("phone", None)
        first_name = validated_data.pop("first_name", None)
        last_name = validated_data.pop("last_name", None)
        validated_data.pop("password", None)
        validated_data.pop("create_username", None)
        validated_data.pop("create_email", None)
        validated_data.pop("create_phone", None)
        changed = []
        if email is not None:
            user.email = email
            changed.append("email")
        if phone is not None:
            user.phone = phone or None
            changed.append("phone")
        if first_name is not None:
            user.first_name = first_name
            changed.append("first_name")
        if last_name is not None:
            user.last_name = last_name
            changed.append("last_name")
        if changed:
            user.save(update_fields=changed)
        return super().update(instance, validated_data)

    def create(self, validated_data):
        password = validated_data.pop("password", "") or "ChangeMe123!"
        username = validated_data.pop("create_username", None)
        email = validated_data.pop("create_email", "")
        phone = validated_data.pop("create_phone", None) or None
        first_name = validated_data.pop("first_name", "")
        last_name = validated_data.pop("last_name", "")
        if not username:
            raise serializers.ValidationError({"create_username": "Required"})
        user = User.objects.create_user(
            username=username,
            email=email or f"{username}@pdn.local",
            password=password,
            role=User.Role.GUARDIAN,
            phone=phone,
            first_name=first_name,
            last_name=last_name,
        )
        return GuardianProfile.objects.create(user=user, **validated_data)


class StudentOpsSerializer(serializers.ModelSerializer):
    guardian_name = serializers.SerializerMethodField()
    guardian_phone = serializers.SerializerMethodField()
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)
    photo = serializers.SerializerMethodField()
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    create_username = serializers.CharField(write_only=True, required=False)
    create_email = serializers.EmailField(write_only=True, required=False, allow_blank=True)
    create_phone = serializers.CharField(write_only=True, required=False, allow_blank=True)
    batch = serializers.UUIDField(write_only=True, required=False)

    class Meta:
        model = StudentProfile
        fields = [
            "id",
            "full_name",
            "student_id",
            "date_of_birth",
            "guardian",
            "guardian_name",
            "guardian_phone",
            "secondary_guardian",
            "branch",
            "branch_name",
            "status",
            "joined_on",
            "emergency_contact_name",
            "emergency_contact_phone",
            "medical_notes",
            "photo",
            "photo_consent",
            "user",
            "username",
            "created_at",
            "password",
            "create_username",
            "create_email",
            "create_phone",
            "batch",
        ]
        read_only_fields = ["student_id", "created_at", "user", "photo"]

    def get_guardian_name(self, obj):
        return obj.guardian.user.get_full_name() if obj.guardian_id else ""

    def get_guardian_phone(self, obj):
        return obj.guardian.user.phone if obj.guardian_id else None

    def get_photo(self, obj):
        if not obj.photo:
            return None
        request = self.context.get("request")
        url = obj.photo.url
        return request.build_absolute_uri(url) if request else url

    def create(self, validated_data):
        from django.db import transaction

        from apps.academics.models import Enrollment

        password = validated_data.pop("password", "") or "ChangeMe123!"
        username = validated_data.pop("create_username", None)
        email = validated_data.pop("create_email", "") or ""
        phone = validated_data.pop("create_phone", None) or None
        batch_id = validated_data.pop("batch", None)
        if not username:
            raise serializers.ValidationError({"create_username": "Required for portal login"})
        if User.objects.filter(username__iexact=username).exists():
            raise serializers.ValidationError({"create_username": "Username already taken"})

        branch = validated_data["branch"]
        validated_data["student_id"] = StudentIDCounter.generate_id(branch)

        with transaction.atomic():
            user = User.objects.create_user(
                username=username,
                email=email or f"{username}@pdn.local",
                password=password,
                role=User.Role.STUDENT,
                phone=phone,
                first_name=(validated_data.get("full_name") or "").split(" ", 1)[0],
                last_name=(
                    (validated_data.get("full_name") or "").split(" ", 1)[1]
                    if " " in (validated_data.get("full_name") or "")
                    else ""
                ),
            )
            student = StudentProfile.objects.create(user=user, **validated_data)
            if batch_id:
                Enrollment.objects.create(student=student, batch_id=batch_id, status="ACTIVE")
        return student


class StaffOpsSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    full_name = serializers.SerializerMethodField()
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    create_username = serializers.CharField(write_only=True, required=False)
    create_email = serializers.EmailField(write_only=True, required=False)
    create_phone = serializers.CharField(write_only=True, required=False, allow_blank=True)
    first_name = serializers.CharField(required=False, allow_blank=True)
    last_name = serializers.CharField(required=False, allow_blank=True)

    class Meta:
        model = StaffProfile
        fields = [
            "id",
            "username",
            "email",
            "phone",
            "full_name",
            "branch",
            "bio",
            "is_teacher",
            "can_record_payments",
            "created_at",
            "password",
            "create_username",
            "create_email",
            "create_phone",
            "first_name",
            "last_name",
        ]
        read_only_fields = ["id", "created_at"]

    def get_full_name(self, obj):
        return obj.user.get_full_name()

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["email"] = instance.user.email
        data["phone"] = instance.user.phone
        data["first_name"] = instance.user.first_name
        data["last_name"] = instance.user.last_name
        return data

    def update(self, instance, validated_data):
        user = instance.user
        email = validated_data.pop("email", None)
        phone = validated_data.pop("phone", None)
        first_name = validated_data.pop("first_name", None)
        last_name = validated_data.pop("last_name", None)
        validated_data.pop("password", None)
        validated_data.pop("create_username", None)
        validated_data.pop("create_email", None)
        validated_data.pop("create_phone", None)
        changed = []
        if email is not None:
            user.email = email
            changed.append("email")
        if phone is not None:
            user.phone = phone or None
            changed.append("phone")
        if first_name is not None:
            user.first_name = first_name
            changed.append("first_name")
        if last_name is not None:
            user.last_name = last_name
            changed.append("last_name")
        if changed:
            user.save(update_fields=changed)
        return super().update(instance, validated_data)

    def create(self, validated_data):
        password = validated_data.pop("password", "") or "ChangeMe123!"
        username = validated_data.pop("create_username", None)
        email = validated_data.pop("create_email", "")
        phone = validated_data.pop("create_phone", None) or None
        first_name = validated_data.pop("first_name", "")
        last_name = validated_data.pop("last_name", "")
        if not username:
            raise serializers.ValidationError({"create_username": "Required"})
        user = User.objects.create_user(
            username=username,
            email=email or f"{username}@pdn.local",
            password=password,
            role=User.Role.STAFF,
            phone=phone,
            first_name=first_name,
            last_name=last_name,
            is_staff=True,
        )
        return StaffProfile.objects.create(user=user, **validated_data)


class InvoiceOpsSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    student_code = serializers.CharField(source="student.student_id", read_only=True)

    class Meta:
        model = Invoice
        fields = "__all__"


class PaymentOpsSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.full_name", read_only=True)

    class Meta:
        model = Payment
        fields = "__all__"


class ReceiptOpsSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="payment.student.full_name", read_only=True)
    pdf_url = serializers.SerializerMethodField()

    class Meta:
        model = Receipt
        fields = "__all__"

    def get_pdf_url(self, obj):
        if obj.pdf_file:
            request = self.context.get("request")
            url = obj.pdf_file.url
            return request.build_absolute_uri(url) if request else url
        return None


class FeePlanOpsSerializer(serializers.ModelSerializer):
    class Meta:
        model = FeePlan
        fields = "__all__"


class FeeAssignmentOpsSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    plan_name = serializers.CharField(source="fee_plan.name", read_only=True)

    class Meta:
        model = StudentFeeAssignment
        fields = "__all__"


class OfflinePaymentSerializer(serializers.Serializer):
    student_id = serializers.UUIDField()
    amount_paise = serializers.IntegerField(min_value=1)
    method = serializers.ChoiceField(
        choices=["CASH", "CHEQUE", "BANK_TRANSFER", "UPI_MANUAL"]
    )
    reference_note = serializers.CharField(required=False, allow_blank=True)


class EnquiryOpsSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdmissionEnquiry
        fields = "__all__"


class DemoBookingOpsSerializer(serializers.ModelSerializer):
    class Meta:
        model = DemoBooking
        fields = "__all__"


class GalleryOpsSerializer(serializers.ModelSerializer):
    class Meta:
        model = GalleryItem
        fields = "__all__"


class EventOpsSerializer(serializers.ModelSerializer):
    class Meta:
        model = Event
        fields = "__all__"


class TestimonialOpsSerializer(serializers.ModelSerializer):
    class Meta:
        model = Testimonial
        fields = "__all__"


class PageOpsSerializer(serializers.ModelSerializer):
    class Meta:
        model = Page
        fields = "__all__"


class ResourceOpsSerializer(serializers.ModelSerializer):
    course_title = serializers.CharField(source="course.title", default=None, read_only=True)
    level_name = serializers.CharField(source="level.name", default=None, read_only=True)
    branch_name = serializers.CharField(source="branch.name", default=None, read_only=True)
    link = serializers.SerializerMethodField()

    class Meta:
        model = Resource
        fields = [
            "id",
            "title",
            "description",
            "kind",
            "file",
            "url",
            "link",
            "course",
            "course_title",
            "level",
            "level_name",
            "branch",
            "branch_name",
            "is_published",
            "display_order",
            "created_at",
        ]
        extra_kwargs = {"file": {"required": False, "allow_null": True}}

    def validate(self, attrs):
        uploaded = attrs.get("file", getattr(self.instance, "file", None))
        url = attrs.get("url", getattr(self.instance, "url", "") if self.instance else "")
        if not uploaded and not url:
            raise serializers.ValidationError("Upload a file or provide a URL.")
        return attrs

    def get_link(self, obj):
        if obj.file:
            request = self.context.get("request")
            return request.build_absolute_uri(obj.file.url) if request else obj.file.url
        return obj.url


class AuditLogOpsSerializer(serializers.ModelSerializer):
    actor_username = serializers.CharField(source="actor.username", read_only=True)

    class Meta:
        model = AuditLog
        fields = [
            "id",
            "actor",
            "actor_username",
            "action",
            "target_object_id",
            "before_state",
            "after_state",
            "ip_address",
            "created_at",
        ]


class AttendanceOpsSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    session_starts_at = serializers.DateTimeField(source="session.starts_at", read_only=True)

    class Meta:
        model = Attendance
        fields = "__all__"
