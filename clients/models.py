from django.db import models

class Client(models.Model):
    name = models.CharField(max_length=255)
    ruc = models.CharField(max_length=13, unique=True, help_text="RUC or ID.")
    address = models.CharField(max_length=255, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    is_active = models.BooleanField(default=True)
    
    def __str__(self):
        return self.name