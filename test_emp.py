import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'arch_bureau.settings')
django.setup()

from bureau.models import Employee
for e in Employee.objects.all():
    print(f"ID: {e.id}, Name: {e.full_name}, IsActive: {e.is_active}")
