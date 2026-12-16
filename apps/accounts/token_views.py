"""Bearer-token auth for the mobile app. The website keeps using session cookies."""

from drf_spectacular.utils import extend_schema
from rest_framework import permissions, response, serializers, status, views
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from .models import User
from .otp import OTPService
from .serializers import LoginSerializer, OTPVerifySerializer, UserSerializer
from .services import log_audit_event
from .views import LoginThrottle, normalize_phone


class TokenPairSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()
    user = UserSerializer()


class RefreshInputSerializer(serializers.Serializer):
    refresh = serializers.CharField()


def token_payload(user: User) -> dict:
    refresh = RefreshToken.for_user(user)
    return {
        "access": str(refresh.access_token),
        "refresh": str(refresh),
        "user": UserSerializer(user).data,
    }


class MobileLoginView(views.APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []
    throttle_classes = [LoginThrottle]

    @extend_schema(request=LoginSerializer, responses={200: TokenPairSerializer})
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        log_audit_event(
            actor=user, action="MOBILE_PASSWORD_LOGIN", ip_address=request.META.get("REMOTE_ADDR")
        )
        return response.Response(token_payload(user))


class MobileOTPVerifyView(views.APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []
    throttle_classes = [LoginThrottle]

    @extend_schema(request=OTPVerifySerializer, responses={200: TokenPairSerializer})
    def post(self, request):
        serializer = OTPVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        phone = normalize_phone(serializer.validated_data["phone"])
        if not OTPService.verify(phone, serializer.validated_data["otp"]):
            return response.Response(
                {"detail": "Invalid or expired OTP."}, status=status.HTTP_400_BAD_REQUEST
            )
        user = User.objects.filter(phone=phone, is_active=True).first()
        if user is None:
            return response.Response(
                {"detail": "Phone number verified, but no account exists."},
                status=status.HTTP_404_NOT_FOUND,
            )
        log_audit_event(
            actor=user, action="MOBILE_OTP_LOGIN", ip_address=request.META.get("REMOTE_ADDR")
        )
        return response.Response(token_payload(user))


class MobileTokenRefreshView(TokenRefreshView):
    authentication_classes: list = []


class MobileLogoutView(views.APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes: list = []

    @extend_schema(request=RefreshInputSerializer, responses={204: None})
    def post(self, request):
        serializer = RefreshInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            RefreshToken(serializer.validated_data["refresh"]).blacklist()
        except TokenError:
            pass
        return response.Response(status=status.HTTP_204_NO_CONTENT)
