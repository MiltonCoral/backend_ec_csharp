from django.db import models


class Client(models.Model):
    company = models.ForeignKey(
        'core.Company', on_delete=models.CASCADE, related_name='clients',
    )
    name = models.CharField(max_length=255)
    identifier_type = models.CharField(
        max_length=10,
        choices=[('ruc', 'RUC'), ('cedula', 'Cédula')],
        default='ruc',
    )
    identifier_number = models.CharField(max_length=13)
    address = models.CharField(max_length=255, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('company', 'identifier_number')]

    def __str__(self):
        return self.name