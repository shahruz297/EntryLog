from django.db import models
from django.utils import timezone
from django.conf import settings
import datetime


from django.contrib.auth.models import User

class Employee(models.Model):
    POSITION_CHOICES = [
        ('architect', 'Архитектор'),
        ('lead_architect', 'Ведущий архитектор'),
        ('designer', 'Дизайнер'),
        ('constructor', 'Конструктор'),
        ('manager', 'Менеджер'),
        ('intern', 'Стажёр'),
    ]

    SALARY_TYPE_CHOICES = [
        ('salary', 'На оклад'),
        ('percent', 'На процент'),
        ('both', 'Оклад + Процент'),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, null=True, blank=True, verbose_name='Пользователь', related_name='employee_profile')
    full_name = models.CharField(max_length=200, verbose_name='ФИО')
    position = models.CharField(max_length=50, choices=POSITION_CHOICES, verbose_name='Должность')
    avatar = models.ImageField(upload_to='avatars/', blank=True, null=True, verbose_name='Аватар')
    salary_type = models.CharField(max_length=10, choices=SALARY_TYPE_CHOICES, default='salary', verbose_name='Тип оплаты')
    salary = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Оклад (тенге)')
    project_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0, verbose_name='Процент от проекта (%)')
    phone = models.CharField(max_length=20, blank=True, verbose_name='Телефон')
    email = models.EmailField(blank=True, verbose_name='Email')
    hire_date = models.DateField(default=datetime.date.today, verbose_name='Дата найма')
    is_active = models.BooleanField(default=True, verbose_name='Активен')
    created_at = models.DateTimeField(auto_now_add=True)

    def get_initials(self):
        parts = self.full_name.split()
        if len(parts) >= 2:
            return f"{parts[0][0]}{parts[1][0]}"
        return self.full_name[:2].upper()

    def get_position_display_ru(self):
        return dict(self.POSITION_CHOICES).get(self.position, self.position)

    def get_salary_type_display_kz(self):
        return dict(self.SALARY_TYPE_CHOICES).get(self.salary_type, self.salary_type)

    def get_base_salary(self):
        """Returns the fixed salary component (0 if percent-only)."""
        if self.salary_type == 'percent':
            return 0
        return self.salary

    def get_monthly_salary(self, year=None, month=None):
        if year is None or month is None:
            now = timezone.now()
            year, month = now.year, now.month
        total_fines = Fine.objects.filter(
            employee=self,
            date__year=year,
            date__month=month
        ).aggregate(total=models.Sum('amount'))['total'] or 0
        bonus = Bonus.objects.filter(
            employee=self,
            date__year=year,
            date__month=month
        ).aggregate(total=models.Sum('amount'))['total'] or 0

        base = self.get_base_salary()
        project_bonus_total = 0

        # Calculate project percentage bonus for all projects assigned this month
        if self.salary_type in ['percent', 'both'] and self.project_percent > 0:
            assigned_projects = Project.objects.filter(
                responsible=self,
                is_archived=True,
                updated_at__year=year,
                updated_at__month=month
            )
            for p in assigned_projects:
                project_bonus_total += (p.price * self.project_percent / 100)

        # Stage-based earnings: sum price of stages completed by this employee this month
        stage_earnings = ProjectStage.objects.filter(
            completed_by=self,
            is_completed=True,
            project__is_archived=True,
            completed_at__year=year,
            completed_at__month=month,
        ).aggregate(total=models.Sum('price'))['total'] or 0

        # Floor-based earnings: sum price of floors completed by this employee this month
        floor_earnings = ProjectFloor.objects.filter(
            completed_by=self,
            is_completed=True,
            project__is_archived=True,
            completed_at__year=year,
            completed_at__month=month,
        ).aggregate(total=models.Sum('price'))['total'] or 0

        return base - total_fines + bonus + project_bonus_total + stage_earnings + floor_earnings

    def __str__(self):
        return f"{self.full_name} ({self.get_position_display()})"

    class Meta:
        verbose_name = 'Сотрудник'
        verbose_name_plural = 'Сотрудники'
        ordering = ['full_name']


class Attendance(models.Model):
    STATUS_CHOICES = [
        ('present', 'На месте'),
        ('late', 'Опоздание'),
        ('left', 'Ушла'),
        ('absent', 'Отсутствует'),
    ]

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='attendances', verbose_name='Сотрудник')
    date = models.DateField(default=datetime.date.today, verbose_name='Дата')
    check_in = models.TimeField(null=True, blank=True, verbose_name='Время прихода')
    check_out = models.TimeField(null=True, blank=True, verbose_name='Время ухода')
    check_in_photo = models.ImageField(upload_to='attendance_photos/', blank=True, null=True, verbose_name='Фото при приходе')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='absent', verbose_name='Статус')
    late_minutes = models.IntegerField(default=0, verbose_name='Опоздание (минут)')
    notes = models.TextField(blank=True, verbose_name='Примечания')

    def calculate_late_minutes(self):
        if self.check_in:
            work_start = datetime.time(settings.WORK_START_HOUR, settings.WORK_START_MINUTE)
            if self.check_in > work_start:
                check_in_dt = datetime.datetime.combine(datetime.date.today(), self.check_in)
                start_dt = datetime.datetime.combine(datetime.date.today(), work_start)
                delta = check_in_dt - start_dt
                return int(delta.total_seconds() / 60)
        return 0

    def get_hours_worked(self):
        if self.check_in and self.check_out:
            check_in_dt = datetime.datetime.combine(self.date, self.check_in)
            check_out_dt = datetime.datetime.combine(self.date, self.check_out)
            delta = check_out_dt - check_in_dt
            return round(delta.total_seconds() / 3600)
        return 0

    def save(self, *args, **kwargs):
        if self.check_in:
            work_start = datetime.time(settings.WORK_START_HOUR, settings.WORK_START_MINUTE)
            self.late_minutes = self.calculate_late_minutes()
            if self.check_out:
                self.status = 'left'
            elif self.check_in > work_start:
                self.status = 'late'
            else:
                self.status = 'present'
        else:
            self.status = 'absent'
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.employee.full_name} — {self.date}"

    class Meta:
        verbose_name = 'Посещаемость'
        verbose_name_plural = 'Посещаемость'
        ordering = ['-date']
        unique_together = ['employee', 'date']


class Project(models.Model):
    STATUS_CHOICES = [
        ('in_progress', 'В работе'),
        ('review', 'На проверке'),
        ('completed', 'Завершён'),
    ]

    name = models.CharField(max_length=300, verbose_name='Название проекта')
    description = models.TextField(blank=True, verbose_name='Описание')
    price = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Стоимость проекта (тенге)')
    responsible = models.ForeignKey(Employee, on_delete=models.SET_NULL, null=True, related_name='projects', verbose_name='Ответственный')
    deadline = models.DateField(verbose_name='Дедлайн')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='in_progress', verbose_name='Статус')
    is_archived = models.BooleanField(default=False, verbose_name='В архиве')
    revision_count = models.IntegerField(default=0, verbose_name='Количество доработок')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def progress(self):
        """Auto-calculated progress based on completed stages or floors."""
        stages = self.stages.all()
        if stages.exists():
            total = stages.count()
            completed = stages.filter(is_completed=True).count()
            return round((completed / total) * 100) if total > 0 else 0
            
        floors = self.floors.all()
        if floors.exists():
            total = floors.count()
            completed = floors.filter(is_completed=True).count()
            return round((completed / total) * 100) if total > 0 else 0
            
        return 0

    @property
    def current_stage(self):
        """Returns the first uncompleted stage/floor, or the last one if all are completed."""
        stages = self.stages.all()
        if stages.exists():
            uncompleted = stages.filter(is_completed=False).order_by('id').first()
            if uncompleted:
                return uncompleted
            return stages.order_by('id').last()
            
        floors = self.floors.all()
        if floors.exists():
            uncompleted = floors.filter(is_completed=False).order_by('floor_number').first()
            if uncompleted:
                return uncompleted
            return floors.order_by('floor_number').last()
            
        return None

    def days_until_deadline(self):
        today = datetime.date.today()
        delta = self.deadline - today
        return delta.days

    def is_overdue(self):
        return datetime.date.today() > self.deadline and self.status != 'completed'

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = 'Проект'
        verbose_name_plural = 'Проекты'
        ordering = ['deadline']


class ProjectStage(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='stages', verbose_name='Проект')
    name = models.CharField(max_length=200, verbose_name='Название этапа')
    price = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Оплата за этап (тенге)')
    order = models.IntegerField(default=0, verbose_name='Порядок')
    is_completed = models.BooleanField(default=False, verbose_name='Завершён')
    completed_by = models.ForeignKey(Employee, on_delete=models.SET_NULL, null=True, blank=True, related_name='completed_stages', verbose_name='Завершил')
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name='Дата завершения')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.project.name} — {self.name}"

    class Meta:
        verbose_name = 'Этап проекта'
        verbose_name_plural = 'Этапы проекта'
        ordering = ['order', 'id']


class ProjectFloor(models.Model):
    """Этаж — floor-based work unit, separate from stages."""
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='floors', verbose_name='Проект')
    floor_number = models.IntegerField(verbose_name='Номер этажа')
    price = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Оплата за этаж (тенге)')
    is_completed = models.BooleanField(default=False, verbose_name='Завершён')
    completed_by = models.ForeignKey(Employee, on_delete=models.SET_NULL, null=True, blank=True, related_name='completed_floors', verbose_name='Завершил')
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name='Дата завершения')
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def name(self):
        return f"Этаж {self.floor_number}"

    def __str__(self):
        return f"{self.project.name} — Этаж {self.floor_number}"

    class Meta:
        verbose_name = 'Этаж проекта'
        verbose_name_plural = 'Этажи проекта'
        ordering = ['floor_number']


class FineType(models.Model):
    """Custom fine types that admin can add and edit."""
    code = models.CharField(max_length=50, unique=True, verbose_name='Код')
    name = models.CharField(max_length=200, verbose_name='Название')
    amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Сумма (тенге)')
    is_system = models.BooleanField(default=False, verbose_name='Системный')

    def __str__(self):
        return f"{self.name} — {self.amount} ₸"

    class Meta:
        verbose_name = 'Вид штрафа'
        verbose_name_plural = 'Виды штрафов'
        ordering = ['name']


class BonusType(models.Model):
    """Custom bonus types that admin can add and edit."""
    code = models.CharField(max_length=50, unique=True, verbose_name='Код')
    name = models.CharField(max_length=200, verbose_name='Название')
    amount = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name='Сумма по умолч. (тенге)')

    def __str__(self):
        return f"{self.name}"

    class Meta:
        verbose_name = 'Вид бонуса'
        verbose_name_plural = 'Виды бонусов'
        ordering = ['name']


class Fine(models.Model):
    FINE_TYPE_CHOICES = [
        ('late_under_30', 'Опоздание до 30 мин'),
        ('late_over_30', 'Опоздание более 30 мин'),
        ('absence', 'Прогул без уважительной причины'),
        ('deadline_3', 'Просрочка дедлайна (до 3 дней)'),
        ('deadline_7', 'Просрочка дедлайна (3–7 дней)'),
        ('deadline_more', 'Просрочка дедлайна (более 7 дней)'),
        ('bad_quality', 'Некачественная сдача работы'),
        ('manual', 'Ручной штраф'),
    ]

    FINE_AMOUNTS = {
        'late_under_30': 2500,
        'late_over_30': 5000,
        'absence': 15000,
        'deadline_3': 10000,
        'deadline_7': 20000,
        'deadline_more': 35000,
        'bad_quality': 5000,
    }

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='fines', verbose_name='Сотрудник')
    fine_type = models.CharField(max_length=50, verbose_name='Тип штрафа')
    amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Сумма (тенге)')
    is_percent = models.BooleanField(default=False, verbose_name='Штраф в %')
    percent_value = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name='% штрафа')
    date = models.DateField(default=datetime.date.today, verbose_name='Дата')
    reason = models.TextField(blank=True, verbose_name='Причина')
    attendance = models.ForeignKey(Attendance, on_delete=models.SET_NULL, null=True, blank=True, related_name='fines', verbose_name='Запись посещаемости')

    def get_fine_type_display(self):
        # Check DB first (allows admin to override name)
        try:
            ft = FineType.objects.get(code=self.fine_type)
            return ft.name
        except FineType.DoesNotExist:
            pass
        # Fall back to hardcoded choices
        for code, name in self.FINE_TYPE_CHOICES:
            if self.fine_type == code:
                return name
        return self.fine_type

    def save(self, *args, **kwargs):
        if not self.amount:
            try:
                ft = FineType.objects.get(code=self.fine_type)
                self.amount = ft.amount
            except FineType.DoesNotExist:
                if self.fine_type in self.FINE_AMOUNTS:
                    self.amount = self.FINE_AMOUNTS[self.fine_type]
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.employee.full_name} — {self.get_fine_type_display()} — {self.amount} ₸"

    class Meta:
        verbose_name = 'Штраф'
        verbose_name_plural = 'Штрафы'
        ordering = ['-date']


class Bonus(models.Model):
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='bonuses', verbose_name='Сотрудник')
    bonus_type = models.CharField(max_length=50, default='manual', verbose_name='Тип бонуса')
    amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='Сумма бонуса')
    is_percent = models.BooleanField(default=False, verbose_name='Бонус в %')
    percent_value = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True, verbose_name='% бонуса')
    date = models.DateField(default=datetime.date.today, verbose_name='Дата')
    reason = models.TextField(blank=True, verbose_name='Причина')

    def get_bonus_type_display(self):
        if self.bonus_type == 'manual':
            return 'Бонус'
        try:
            bt = BonusType.objects.get(code=self.bonus_type)
            return bt.name
        except BonusType.DoesNotExist:
            return self.bonus_type

    def __str__(self):
        return f"{self.employee.full_name} — {self.get_bonus_type_display()} {self.amount} ₸"

    class Meta:
        verbose_name = 'Бонус'
        verbose_name_plural = 'Бонусы'
        ordering = ['-date']
