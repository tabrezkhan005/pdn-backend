import re

from django.contrib.auth import authenticate
from rest_framework import serializers

from .models import StudentProfile, User

_PHONE_LOGIN_RE = re.compile(r"^\+?[\d\s\-()]{10,20}$")


class ChildStudentSerializer(serializers.ModelSerializer):
    photo = serializers.SerializerMethodField()

    class Meta:
        model = StudentProfile
        fields = ["id", "full_name", "student_id", "photo"]

    def get_photo(self, obj):
        if not obj.photo:
            return None
        request = self.context.get("request")
        url = obj.photo.url
        return request.build_absolute_uri(url) if request else url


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
        return ChildStudentSerializer(qs, many=True, context=self.context).data

    def get_student_profile(self, obj):
        if obj.role != User.Role.STUDENT or not hasattr(obj, "student_profile"):
            return None
        return ChildStudentSerializer(obj.student_profile, context=self.context).data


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
        if username and _PHONE_LOGIN_RE.fullmatch(username):
            raise serializers.ValidationError("Invalid username or password.")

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
