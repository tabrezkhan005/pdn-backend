from django.contrib.auth import authenticate
from rest_framework import serializers

from .models import StudentProfile, User


class ChildStudentSerializer(serializers.ModelSerializer):
    class Meta:
        model = StudentProfile
        fields = ["id", "full_name", "student_id"]


class UserSerializer(serializers.ModelSerializer):
    children = serializers.SerializerMethodField()
    student_profile = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "first_name",
            "last_name",
            "email",
            "phone",
            "role",
            "children",
            "student_profile",
        ]

    def get_children(self, obj):
        if obj.role != User.Role.GUARDIAN or not hasattr(obj, "guardian_profile"):
            return []
        qs = StudentProfile.objects.filter(guardian=obj.guardian_profile).order_by("full_name")
        return ChildStudentSerializer(qs, many=True).data

    def get_student_profile(self, obj):
        if obj.role != User.Role.STUDENT or not hasattr(obj, "student_profile"):
            return None
        return ChildStudentSerializer(obj.student_profile).data


class OTPRequestSerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)


class OTPVerifySerializer(serializers.Serializer):
    phone = serializers.CharField(max_length=20)
    otp = serializers.CharField(max_length=6)


class LoginSerializer(serializers.Serializer):
    """Portal login: username + password. Email still accepted for legacy/smoke clients."""

    username = serializers.CharField(required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    password = serializers.CharField(write_only=True)

    def validate(self, data):
        password = data.get("password")
        username = (data.get("username") or "").strip()
        email = (data.get("email") or "").strip()
        if not username and not email:
            raise serializers.ValidationError("Username or email is required.")

        user_obj = None
        if username:
            user_obj = User.objects.filter(username__iexact=username).first()
            if user_obj is None and "@" in username:
                user_obj = User.objects.filter(email__iexact=username).first()
        if user_obj is None and email:
            user_obj = User.objects.filter(email__iexact=email).first()
        if user_obj is None:
            raise serializers.ValidationError("Invalid username or password.")

        user = authenticate(username=user_obj.username, password=password)
        if not user:
            raise serializers.ValidationError("Invalid username or password.")

        data["user"] = user
        return data
