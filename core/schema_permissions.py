from rest_framework.permissions import BasePermission


class IsStaffOrDebug(BasePermission):
    def has_permission(self, request, view):
        from django.conf import settings
        return settings.DEBUG or request.user.is_staff
