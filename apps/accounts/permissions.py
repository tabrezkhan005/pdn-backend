from rest_framework import permissions


class IsAdmin(permissions.IsAuthenticated):
    """True only when user.role == ADMIN. Django is_staff is irrelevant."""

    def has_permission(self, request, view):
        return (
            super().has_permission(request, view)
            and getattr(request.user, "role", None) == "ADMIN"
        )


class IsAdminOrStaff(permissions.IsAuthenticated):
    def has_permission(self, request, view):
        return super().has_permission(request, view) and getattr(
            request.user, "role", None
        ) in ("ADMIN", "STAFF")


class IsGuardianOfStudent(permissions.IsAuthenticated):
    """Object permission: guardian linked to the student, the student themself, or admin."""

    def has_object_permission(self, request, view, obj):
        user = request.user
        role = getattr(user, "role", None)
        if role == "ADMIN":
            return True
        student = obj
        if hasattr(obj, "student"):
            student = obj.student
        if role == "GUARDIAN" and hasattr(user, "guardian_profile"):
            return student.guardian_id == user.guardian_profile.id
        if role == "STUDENT" and hasattr(user, "student_profile"):
            return student.id == user.student_profile.id
        return False


def can_create_online_payment_order(user, student) -> bool:
    """Guardians (own children), the student, and admins only — never teachers."""
    role = getattr(user, "role", None)
    if role == "ADMIN":
        return True
    if role == "GUARDIAN" and hasattr(user, "guardian_profile"):
        return student.guardian_id == user.guardian_profile.id
    if role == "STUDENT" and hasattr(user, "student_profile"):
        return student.id == user.student_profile.id
    return False


def can_access_payment(user, payment) -> bool:
    return can_create_online_payment_order(user, payment.student)
