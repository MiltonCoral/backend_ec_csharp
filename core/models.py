from django.db import models

from core.validators import validate_ruc


class Company(models.Model):
    name = models.CharField(max_length=255)
    ruc = models.CharField(max_length=13, unique=True, validators=[validate_ruc])
    address = models.CharField(max_length=255, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=15.00)
    last_invoice_sequential = models.PositiveIntegerField(default=0)
    plan = models.CharField(max_length=50, default='basic')
    is_active = models.BooleanField(default=True)
    country = models.CharField(max_length=2, default='EC')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class AuditLog(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='audit_logs')
    user = models.ForeignKey(
        'users.CustomUser', on_delete=models.SET_NULL, null=True, related_name='audit_logs'
    )
    action = models.CharField(max_length=100)
    object_type = models.CharField(max_length=50)
    object_id = models.PositiveIntegerField()
    detail = models.JSONField(default=dict)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-timestamp']
