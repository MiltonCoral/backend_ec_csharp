from .models import AuditLog


def log_action(user, action, obj, detail=None):
    AuditLog.objects.create(
        company=user.company,
        user=user,
        action=action,
        object_type=obj.__class__.__name__,
        object_id=obj.pk,
        detail=detail or {},
    )
