from django.urls import path

from .token_views import (
    MobileLoginView,
    MobileLogoutView,
    MobileTokenRefreshView,
)
from .views import (
    CSRFView,
    ForgotPasswordView,
    LoginView,
    LogoutView,
    MeView,
    ResetPasswordView,
)

urlpatterns = [
    path("auth/login/", LoginView.as_view(), name="login"),
    path("auth/logout/", LogoutView.as_view(), name="logout"),
    path("auth/me/", MeView.as_view(), name="me"),
    path("auth/csrf/", CSRFView.as_view(), name="csrf"),
    path("auth/password/forgot/", ForgotPasswordView.as_view(), name="password-forgot"),
    path("auth/password/reset/", ResetPasswordView.as_view(), name="password-reset"),
    path("auth/token/", MobileLoginView.as_view(), name="token-login"),
    path("auth/token/refresh/", MobileTokenRefreshView.as_view(), name="token-refresh"),
    path("auth/token/logout/", MobileLogoutView.as_view(), name="token-logout"),
]
