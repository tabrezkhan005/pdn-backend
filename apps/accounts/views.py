import phonenumbers
from django.contrib.auth import login, logout
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, response, serializers, status, views
from rest_framework.throttling import AnonRateThrottle

from .password_reset import (
    GENERIC_FORGOT_DETAIL,
    confirm_password_reset,
    request_password_reset,
)
from .serializers import (
    LoginSerializer,
    UserSerializer,
)


class LoginThrottle(AnonRateThrottle):
    """Override via settings.LOGIN_THROTTLE_RATE (staging relaxes for demos)."""

    scope = "login"

    def get_rate(self):
        from django.conf import settings

        return getattr(settings, "LOGIN_THROTTLE_RATE", None) or "10/hour"


class DetailSerializer(serializers.Serializer):
    detail = serializers.CharField()


def normalize_phone(phone: str) -> str:
    try:
        parsed = phonenumbers.parse(phone, "IN")
        if phonenumbers.is_valid_number(parsed):
            return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    except phonenumbers.NumberParseException:
        pass
    return phone


class LoginView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [LoginThrottle]
    serializer_class = LoginSerializer

    @method_decorator(ensure_csrf_cookie)
    @extend_schema(request=LoginSerializer, responses={200: UserSerializer})
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = serializer.validated_data["user"]
        login(request, user)

        from .services import log_audit_event

        log_audit_event(
            actor=user, action="PASSWORD_LOGIN", ip_address=request.META.get("REMOTE_ADDR")
        )

        return response.Response(UserSerializer(user, context={"request": request}).data)


class LogoutView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = DetailSerializer

    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        logout(request)
        return response.Response(status=status.HTTP_204_NO_CONTENT)


class MeView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = UserSerializer

    @extend_schema(responses={200: UserSerializer})
    def get(self, request):
        return response.Response(UserSerializer(request.user, context={"request": request}).data)


class PasswordResetThrottle(AnonRateThrottle):
    scope = "password_reset"

    def get_rate(self):
        from django.conf import settings

        return getattr(settings, "PASSWORD_RESET_THROTTLE_RATE", None) or "8/hour"


class ForgotPasswordSerializer(serializers.Serializer):
    username = serializers.CharField()


class ResetPasswordSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    password = serializers.CharField(write_only=True)


class ForgotPasswordView(views.APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []
    throttle_classes = [PasswordResetThrottle]
    serializer_class = ForgotPasswordSerializer

    @extend_schema(request=ForgotPasswordSerializer, responses={200: DetailSerializer})
    def post(self, request):
        serializer = ForgotPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        request_password_reset(serializer.validated_data["username"])
        return response.Response({"detail": GENERIC_FORGOT_DETAIL})


class ResetPasswordView(views.APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []
    throttle_classes = [PasswordResetThrottle]
    serializer_class = ResetPasswordSerializer

    @extend_schema(request=ResetPasswordSerializer, responses={200: DetailSerializer})
    def post(self, request):
        serializer = ResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            confirm_password_reset(
                serializer.validated_data["uid"],
                serializer.validated_data["token"],
                serializer.validated_data["password"],
            )
        except ValueError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        return response.Response({"detail": "Password updated. You can sign in now."})


class CSRFView(views.APIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = DetailSerializer

    @method_decorator(ensure_csrf_cookie)
    @extend_schema(responses={200: DetailSerializer})
    def get(self, request):
        return response.Response({"detail": "CSRF cookie set"})
