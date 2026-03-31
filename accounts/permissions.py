from rest_framework import permissions


class IsAdmin(permissions.BasePermission):
    """Only Admin users."""
    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.role == 'admin'


class IsManager(permissions.BasePermission):
    """Only Manager users."""
    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.role == 'manager'


class IsRoaster(permissions.BasePermission):
    """Only Roaster users."""
    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.role == 'roaster'


class IsAdminOrManager(permissions.BasePermission):
    """Admin or Manager users."""
    def has_permission(self, request, view):
        return request.user.is_authenticated and request.user.role in ('admin', 'manager')


class IsAdminOrManagerOrReadOnly(permissions.BasePermission):
    """Admin/Manager full access, others read-only."""
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        return request.user.role in ('admin', 'manager')


class RoasterOwnBatchOnly(permissions.BasePermission):
    """Roasters can only access their own batches."""
    def has_object_permission(self, request, view, obj):
        if request.user.role in ('admin', 'manager'):
            return True
        if hasattr(obj, 'roaster'):
            return obj.roaster == request.user
        return True


class NoCostAccessForRoaster(permissions.BasePermission):
    """Roasters cannot access cost information."""
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        return request.user.role != 'roaster'
