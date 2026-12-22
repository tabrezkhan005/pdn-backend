"""Bearer-token auth for the mobile app. The website keeps using session cookies."""

from drf_spectacular.utils import extend_schema
from rest_framework import permissions, response, serializers, status, views
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from .models import User
from .serializers import LoginSerializer, UserSerializer
from .services import log_audit_event
from .views import LoginThrottle


class TokenPairSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()
    user = UserSerializer()


class RefreshInputSerializer(serializers.Serializer):
    refresh = serializers.CharField()


def token_payload(user: User, request=None) -> dict:
    refresh = RefreshToken.for_user(user)
    context = {"request": request} if request is not None else {}
    return {
        "access": str(refresh.access_token),
        "refresh": str(refresh),
        "user": UserSerializer(user, context=context).data,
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
        return response.Response(token_payload(user, request))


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
