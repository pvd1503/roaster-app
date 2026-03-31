from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """Custom User model with role-based access."""
    
    ROLE_CHOICES = [
        ('admin', 'Admin'),
        ('manager', 'Manager'),
        ('roaster', 'Roaster'),
    ]
    
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='roaster')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        db_table = 'users'
        ordering = ['-created_at']
    
    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"
    
    @property
    def is_admin_role(self):
        return self.role == 'admin'
    
    @property
    def is_manager_role(self):
        return self.role == 'manager'
    
    @property
    def is_roaster_role(self):
        return self.role == 'roaster'
