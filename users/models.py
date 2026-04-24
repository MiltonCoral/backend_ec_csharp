from django.db import models
from django.contrib.auth.models import AbstractUser


class CustomUser(AbstractUser):
    email = models.EmailField(unique=True)

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = []

    company = models.ForeignKey(
        'core.Company',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='users',
    )
    role = models.CharField(
        max_length=20,
        choices=[('admin', 'Admin'), ('accountant', 'Accountant'), ('staff', 'Staff')],
        default='staff',
    )