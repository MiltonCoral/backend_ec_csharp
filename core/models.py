from django.core.validators import RegexValidator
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


class EcuadorComplianceProfile(models.Model):
    SRI_ENVIRONMENT_CHOICES = [
        ('PRUEBAS', 'Pruebas'),
        ('PRODUCCION', 'Produccion'),
    ]
    OBLIGADO_CHOICES = [
        ('SI', 'Obligado a llevar contabilidad'),
        ('NO', 'No obligado'),
    ]
    VERIFICATION_STATUS_CHOICES = [
        ('unverified', 'Sin verificar'),
        ('pending_review', 'Revision pendiente'),
        ('verified', 'Verificado'),
    ]
    RIMPE_CHOICES = [
        ('', 'No aplica'),
        ('popular', 'RIMPE Popular'),
        ('emprendedor', 'RIMPE Emprendedor'),
    ]

    company = models.OneToOneField(
        Company, on_delete=models.CASCADE, related_name='ecuador_profile'
    )
    sri_environment = models.CharField(
        max_length=10, choices=SRI_ENVIRONMENT_CHOICES, default='PRUEBAS'
    )
    nombre_comercial = models.CharField(max_length=300, blank=True, default='')
    obligado_contabilidad = models.CharField(
        max_length=2, choices=OBLIGADO_CHOICES, default='SI'
    )
    contribuyente_especial = models.CharField(max_length=20, blank=True, default='')
    rimpe = models.CharField(
        max_length=20, blank=True, default='', choices=RIMPE_CHOICES
    )
    agente_retencion = models.CharField(max_length=20, blank=True, default='')
    default_establishment = models.CharField(
        max_length=3, default='001',
        validators=[RegexValidator(r'^\d{3}$', 'Must be exactly 3 numeric digits.')]
    )
    default_emission_point = models.CharField(
        max_length=3, default='001',
        validators=[RegexValidator(r'^\d{3}$', 'Must be exactly 3 numeric digits.')]
    )
    razon_social_sri = models.CharField(max_length=300, blank=True, default='')
    direccion_matriz_sri = models.CharField(max_length=500, blank=True, default='')
    ruc_lookup_completed_at = models.DateTimeField(null=True, blank=True)
    verification_status = models.CharField(
        max_length=20, choices=VERIFICATION_STATUS_CHOICES, default='unverified'
    )
    profile_confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Ecuador Compliance Profile'

    def __str__(self):
        return f'EcuadorComplianceProfile({self.company.name})'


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
