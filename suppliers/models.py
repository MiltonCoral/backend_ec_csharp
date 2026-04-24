from django.db import models


class Supplier(models.Model):
    company = models.ForeignKey(
        'core.Company', on_delete=models.CASCADE, related_name='suppliers',
    )
    name = models.CharField(max_length=255)
    ruc = models.CharField(max_length=13, blank=True)
    address = models.CharField(max_length=255, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [('company', 'ruc')]

    def __str__(self):
        return self.name
