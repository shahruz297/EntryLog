from django.contrib import admin
from .models import Employee, Attendance, Project, ProjectStage, Fine, FineType, Bonus


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ['full_name', 'position', 'salary', 'is_active', 'hire_date']
    list_filter  = ['position', 'is_active']
    search_fields = ['full_name', 'email']


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display  = ['employee', 'date', 'check_in', 'check_out', 'status', 'late_minutes']
    list_filter   = ['status', 'date']
    search_fields = ['employee__full_name']
    date_hierarchy = 'date'


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display  = ['name', 'responsible', 'deadline', 'status']
    list_filter   = ['status']
    search_fields = ['name']


@admin.register(ProjectStage)
class ProjectStageAdmin(admin.ModelAdmin):
    list_display  = ['project', 'name', 'order', 'is_completed', 'completed_by', 'completed_at']
    list_filter   = ['is_completed']
    search_fields = ['project__name', 'name']


@admin.register(Fine)
class FineAdmin(admin.ModelAdmin):
    list_display  = ['employee', 'fine_type', 'amount', 'date', 'reason']
    list_filter   = ['fine_type', 'date']
    search_fields = ['employee__full_name']


@admin.register(FineType)
class FineTypeAdmin(admin.ModelAdmin):
    list_display  = ['name', 'code', 'amount', 'is_system']
    search_fields = ['name', 'code']


@admin.register(Bonus)
class BonusAdmin(admin.ModelAdmin):
    list_display  = ['employee', 'amount', 'date', 'reason']
    search_fields = ['employee__full_name']
