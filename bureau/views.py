import json
import base64
import datetime
import os
import requests

from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone
from django.db.models import Sum, Count, Avg
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User

from .models import Employee, Attendance, Project, ProjectStage, ProjectFloor, Fine, FineType, BonusType, Bonus

def admin_only(view_func):
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_superuser:
            try:
                profile = request.user.employee_profile
                return redirect('employee_detail', pk=profile.id)
            except Employee.DoesNotExist:
                return redirect('logout')
        return view_func(request, *args, **kwargs)
    return _wrapped_view



# ─── Auth ────────────────────────────────────────────────────────────────────

def login_view(request):
    if request.user.is_authenticated:
        return redirect('overview')
    error = None
    if request.method == 'POST':
        username = request.POST.get('username', '')
        password = request.POST.get('password', '')
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            return redirect(request.GET.get('next', 'overview'))
        else:
            error = 'Неверный логин или пароль'
    return render(request, 'bureau/login.html', {'error': error})


def logout_view(request):
    logout(request)
    return redirect('login')


# ─── Helpers ────────────────────────────────────────────────────────────────

def send_telegram_notification(employee, status, photo_path=None):
    token = getattr(settings, 'TELEGRAM_BOT_TOKEN', '')
    chat_id = getattr(settings, 'TELEGRAM_ADMIN_CHAT_ID', '')
    if not token or not chat_id:
        return
    now = timezone.localtime(timezone.now()).strftime('%H:%M')
    if status == 'late':
        text = f"⚠️ ОПОЗДАНИЕ\n👤 {employee.full_name}\n💼 {employee.get_position_display()}\n🕐 {now}"
    else:
        text = f"✅ ПРИШЁЛ\n👤 {employee.full_name}\n💼 {employee.get_position_display()}\n🕐 {now}"
    try:
        if photo_path and os.path.exists(photo_path):
            with open(photo_path, 'rb') as photo:
                requests.post(
                    f'https://api.telegram.org/bot{token}/sendPhoto',
                    data={'chat_id': chat_id, 'caption': text},
                    files={'photo': photo},
                    timeout=5
                )
        else:
            requests.post(
                f'https://api.telegram.org/bot{token}/sendMessage',
                data={'chat_id': chat_id, 'text': text},
                timeout=5
            )
    except Exception:
        pass


# ─── Overview ────────────────────────────────────────────────────────────────

@login_required
@admin_only
def overview(request):
    today = datetime.date.today()
    now = timezone.now()
    year, month = now.year, now.month

    employees = Employee.objects.filter(is_active=True)
    total_employees = employees.count()

    today_attendances = Attendance.objects.filter(date=today).select_related('employee')
    present_today = today_attendances.filter(status__in=['present', 'late', 'left']).count()

    active_projects = Project.objects.filter(status='in_progress', is_archived=False).count()
    deadlines_this_week = Project.objects.filter(
        deadline__gte=today,
        deadline__lte=today + datetime.timedelta(days=7),
        status__in=['in_progress', 'review'],
        is_archived=False
    ).count()

    monthly_fines = Fine.objects.filter(
        date__year=year, date__month=month
    ).aggregate(total=Sum('amount'))['total'] or 0

    attendance_list = []
    for emp in employees:
        att = today_attendances.filter(employee=emp).first()
        attendance_list.append({'employee': emp, 'attendance': att})

    sidebar_projects = Project.objects.filter(is_archived=False).order_by('status', 'deadline')[:6]

    context = {
        'total_employees': total_employees,
        'present_today': present_today,
        'active_projects': active_projects,
        'deadlines_this_week': deadlines_this_week,
        'monthly_fines': monthly_fines,
        'today_date': today,
        'attendance_list': attendance_list,
        'sidebar_projects': sidebar_projects,
        'tab': 'overview',
    }
    return render(request, 'bureau/overview.html', context)


# ─── Employee Detail ─────────────────────────────────────────────────────────

@login_required
@admin_only
def archive_project(request, project_id):
    if request.method == 'POST':
        project = get_object_or_404(Project, id=project_id)
        if hasattr(project, 'progress') and project.progress == 100:
            project.is_archived = True
            project.save()
            messages.success(request, 'Проект отправлен в историю!')
        else:
            messages.error(request, 'Можно отправить в историю только 100% завершенные проекты.')
    return redirect('overview')

@login_required
def archived_projects(request):
    emp_id = request.GET.get('employee_id')
    
    if request.user.is_superuser:
        if emp_id:
            projects = Project.objects.filter(is_archived=True, responsible_id=emp_id).order_by('-updated_at')
            back_url = reverse('employee_detail', args=[emp_id])
        else:
            projects = Project.objects.filter(is_archived=True).order_by('-updated_at')
            back_url = reverse('overview')
    else:
        profile = getattr(request.user, 'employee_profile', None)
        if profile:
            projects = Project.objects.filter(is_archived=True, responsible=profile).order_by('-updated_at')
            back_url = reverse('employee_detail', args=[profile.id])
        else:
            projects = Project.objects.none()
            back_url = reverse('overview')
    
    for p in projects:
        if p.deadline:
            delta = (p.deadline - datetime.date.today()).days
            p.days_until_deadline = delta
        else:
            p.days_until_deadline = 0

    context = {
        'projects': projects,
        'tab': 'overview' if request.user.is_superuser and not emp_id else '',
        'back_url': back_url,
    }
    return render(request, 'bureau/archived_projects.html', context)

@login_required
def employee_detail(request, pk):
    if not request.user.is_superuser:
        try:
            profile = request.user.employee_profile
            if str(profile.id) != str(pk):
                return redirect('employee_detail', pk=profile.id)
        except Employee.DoesNotExist:
            return redirect('logout')
            
    employee = get_object_or_404(Employee, pk=pk)

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'complete_stage':
            stage_id = request.POST.get('stage_id')
            from .models import ProjectStage
            try:
                stage = ProjectStage.objects.get(id=stage_id)
                stage.is_completed = not stage.is_completed
                if stage.is_completed:
                    stage.completed_by = employee
                    stage.completed_at = timezone.now()
                else:
                    stage.completed_by = None
                    stage.completed_at = None
                stage.save()
                proj = stage.project
                if proj.progress == 100:
                    proj.status = 'completed'
                    proj.save()
                elif proj.status == 'completed' and proj.progress < 100:
                    proj.status = 'in_progress'
                    proj.save()
                messages.success(request, 'Статус этапа изменён!')
            except ProjectStage.DoesNotExist:
                pass
        elif action == 'complete_floor':
            floor_id = request.POST.get('floor_id')
            try:
                floor = ProjectFloor.objects.get(id=floor_id)
                floor.is_completed = not floor.is_completed
                if floor.is_completed:
                    floor.completed_by = employee
                    floor.completed_at = timezone.now()
                else:
                    floor.completed_by = None
                    floor.completed_at = None
                floor.save()
                
                proj = floor.project
                if proj.progress == 100:
                    proj.status = 'completed'
                    proj.save()
                elif proj.status == 'completed' and proj.progress < 100:
                    proj.status = 'in_progress'
                    proj.save()
                    
                messages.success(request, 'Статус этажа изменён!')
            except ProjectFloor.DoesNotExist:
                pass
        elif action == 'toggle_all_floors':
            proj_id = request.POST.get('project_id')
            try:
                proj = Project.objects.get(id=proj_id)
                floors = proj.floors.all()
                all_completed = (proj.progress == 100)
                new_status = not all_completed
                for floor in floors:
                    floor.is_completed = new_status
                    if new_status:
                        floor.completed_by = employee
                        floor.completed_at = timezone.now()
                    else:
                        floor.completed_by = None
                        floor.completed_at = None
                    floor.save()
                
                if new_status:
                    proj.status = 'completed'
                    proj.save()
                elif proj.status == 'completed' and not new_status:
                    proj.status = 'in_progress'
                    proj.save()
                    
                messages.success(request, 'Статус этажной работы изменён!')
            except Project.DoesNotExist:
                pass
        return redirect(request.get_full_path())

    now = timezone.now()
    year = int(request.GET.get('year', now.year))
    month = int(request.GET.get('month', now.month))

    months_ru = ['', 'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
                 'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь']

    # Attendance records for selected month
    attendances = Attendance.objects.filter(
        employee=employee, date__year=year, date__month=month
    ).order_by('-date')

    days_worked = attendances.exclude(status='absent').count()
    lates = attendances.filter(status='late').count()
    hours_worked = sum(a.get_hours_worked() for a in attendances)

    # Fines
    fines = Fine.objects.filter(
        employee=employee, date__year=year, date__month=month
    ).order_by('-date')
    fines_total = fines.aggregate(total=Sum('amount'))['total'] or 0

    # Bonus
    bonuses = Bonus.objects.filter(
        employee=employee, date__year=year, date__month=month
    ).order_by('-date')
    bonus_total = bonuses.aggregate(total=Sum('amount'))['total'] or 0

    net_salary = employee.get_monthly_salary(year, month)

    project_bonus_total = 0
    if employee.salary_type in ['percent', 'both'] and employee.project_percent > 0:
        assigned_projects = Project.objects.filter(
            responsible=employee,
            is_archived=True,
            updated_at__year=year,
            updated_at__month=month
        )
        for p in assigned_projects:
            project_bonus_total += (p.price * employee.project_percent / 100)

    # Stage-based earnings
    from .models import ProjectStage as PS
    stage_earnings = PS.objects.filter(
        completed_by=employee,
        is_completed=True,
        project__is_archived=True,
        completed_at__year=year,
        completed_at__month=month,
    ).aggregate(total=Sum('price'))['total'] or 0
    stage_earnings = float(stage_earnings)

    # Floor-based earnings
    floor_earnings = ProjectFloor.objects.filter(
        completed_by=employee,
        is_completed=True,
        project__is_archived=True,
        completed_at__year=year,
        completed_at__month=month,
    ).aggregate(total=Sum('price'))['total'] or 0
    floor_earnings = float(floor_earnings)

    # Average monthly income from all months with data
    all_months_data = []
    # Get distinct months with attendance
    att_months = Attendance.objects.filter(employee=employee).dates('date', 'month')
    for d in att_months:
        m_net = employee.get_monthly_salary(d.year, d.month)
        all_months_data.append(float(m_net))
    avg_income = round(sum(all_months_data) / len(all_months_data), 0) if all_months_data else float(employee.get_base_salary())

    # Projects where employee is responsible OR appears in completed_stages
    projects = Project.objects.filter(
        responsible=employee,
        is_archived=False
    ).order_by('-updated_at').prefetch_related('stages', 'floors').distinct()

    # Total attendance all time
    total_days_all = Attendance.objects.filter(employee=employee).exclude(status='absent').count()

    # Avg check_in for this month
    month_checkins = attendances.filter(check_in__isnull=False)
    avg_checkin = None
    if month_checkins.exists():
        total_seconds = sum(
            a.check_in.hour * 3600 + a.check_in.minute * 60 + a.check_in.second
            for a in month_checkins
        )
        avg_s = total_seconds // month_checkins.count()
        avg_checkin = f"{avg_s // 3600:02d}:{(avg_s % 3600) // 60:02d}"

    # Attendance % this month (assume 22 working days)
    working_days_in_month = 22
    attendance_pct = round((days_worked / working_days_in_month) * 100) if working_days_in_month > 0 else 0
    attendance_pct = min(attendance_pct, 100)

    # Hours % (assume 176 hours/month = 22 days * 8 hours)
    hours_pct = round((hours_worked / 176) * 100) if hours_worked > 0 else 0
    hours_pct = min(hours_pct, 100)

    # Handle stage completion by employee
    if request.method == 'POST' and request.POST.get('action') == 'complete_stage':
        stage_id = request.POST.get('stage_id')
        try:
            # Allow the employee themselves (or admin) to complete any stage shown on their page
            stage = ProjectStage.objects.get(id=stage_id)
            # Security: only allow if viewed employee is the request user's profile, or admin
            if request.user.is_superuser or (hasattr(request.user, 'employee_profile') and request.user.employee_profile.id == employee.id):
                stage.is_completed = not stage.is_completed
                if stage.is_completed:
                    stage.completed_by = employee
                    stage.completed_at = timezone.now()
                else:
                    stage.completed_by = None
                    stage.completed_at = None
                stage.save()
        except ProjectStage.DoesNotExist:
            pass
        return redirect(f'/employee/{pk}/?year={year}&month={month}')

    fine_types = Fine.FINE_TYPE_CHOICES
    custom_fine_types = FineType.objects.all()
    bonus_types = BonusType.objects.all()

    context = {
        'employee': employee,
        'attendances': attendances,
        'days_worked': days_worked,
        'hours_worked': round(hours_worked),
        'lates': lates,
        'fines': fines,
        'fines_total': fines_total,
        'bonuses': bonuses,
        'bonus_total': bonus_total,
        'project_bonus_total': project_bonus_total,
        'stage_earnings': stage_earnings,
        'floor_earnings': floor_earnings,
        'net_salary': net_salary,
        'avg_income': avg_income,
        'projects': projects,
        'total_days_all': total_days_all,
        'avg_checkin': avg_checkin,
        'attendance_pct': attendance_pct,
        'hours_pct': hours_pct,
        'year': year,
        'month': month,
        'month_name': months_ru[month],
        'tab': 'attendance',
        'fine_types': fine_types,
        'custom_fine_types': custom_fine_types,
        'bonus_types': bonus_types,
    }
    return render(request, 'bureau/employee_detail.html', context)


# ─── Attendance ──────────────────────────────────────────────────────────────

@login_required
@admin_only
def attendance_view(request):
    today = datetime.date.today()
    employees = Employee.objects.filter(is_active=True)

    today_records = Attendance.objects.filter(date=today).select_related('employee')
    attendance_map = {r.employee_id: r for r in today_records}

    display_list = []
    for emp in employees:
        att = attendance_map.get(emp.id)
        display_list.append({'employee': emp, 'attendance': att})

    context = {
        'employees': employees,
        'display_list': display_list,
        'today_date': today,
        'tab': 'attendance',
    }
    return render(request, 'bureau/attendance.html', context)


@csrf_exempt
@login_required
def checkin(request):
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    employee_id = request.POST.get('employee_id')
    action = request.POST.get('action', 'checkin')
    photo_data = request.POST.get('photo')

    if not employee_id:
        return JsonResponse({'error': 'Не указан сотрудник'}, status=400)

    employee = get_object_or_404(Employee, id=employee_id)
    today = datetime.date.today()
    now_local = timezone.localtime(timezone.now())
    current_time = now_local.time()

    att, created = Attendance.objects.get_or_create(
        employee=employee,
        date=today,
        defaults={'status': 'absent'}
    )

    photo_path = None
    if photo_data and action == 'checkin':
        try:
            header, encoded = photo_data.split(',', 1)
            img_data = base64.b64decode(encoded)
            photo_dir = os.path.join(settings.MEDIA_ROOT, 'attendance_photos')
            os.makedirs(photo_dir, exist_ok=True)
            filename = f"{employee.id}_{today.strftime('%Y%m%d')}.jpg"
            photo_path = os.path.join(photo_dir, filename)
            with open(photo_path, 'wb') as f:
                f.write(img_data)
            att.check_in_photo = f"attendance_photos/{filename}"
        except Exception:
            pass

    if action == 'checkin' and not att.check_in:
        att.check_in = current_time
        att.save()

        work_start = datetime.time(settings.WORK_START_HOUR, settings.WORK_START_MINUTE)
        fine_created = None
        if current_time > work_start:
            late_minutes = att.late_minutes
            if late_minutes <= 30:
                fine_type = 'late_under_30'
                fine_amount = 2500
            else:
                fine_type = 'late_over_30'
                fine_amount = 5000
            fine_created = Fine.objects.create(
                employee=employee,
                fine_type=fine_type,
                amount=fine_amount,
                date=today,
                reason=f"Опоздание на {late_minutes} мин",
                attendance=att
            )

        send_telegram_notification(employee, att.status, photo_path)

        return JsonResponse({
            'success': True,
            'message': f"{employee.full_name} пришёл в {current_time.strftime('%H:%M')}",
            'status': att.status,
            'status_display': att.get_status_display(),
            'check_in': current_time.strftime('%H:%M'),
            'late_minutes': att.late_minutes,
            'fine': float(fine_created.amount) if fine_created else None,
        })

    elif action == 'checkout' and att.check_in and not att.check_out:
        att.check_out = current_time
        att.status = 'left'
        att.save()

        return JsonResponse({
            'success': True,
            'message': f"{employee.full_name} ушёл в {current_time.strftime('%H:%M')}",
            'status': 'left',
            'status_display': 'Ушёл',
            'check_out': current_time.strftime('%H:%M'),
            'hours_worked': att.get_hours_worked(),
        })
    elif action == 'checkout' and not att.check_in:
        return JsonResponse({
            'success': False,
            'message': 'Сначала отметьтесь при приходе!'
        })
    else:
        return JsonResponse({
            'success': False,
            'message': 'Уже отмечено'
        })


# ─── Projects ─────────────────────────────────────────────────────────────────

@login_required
@admin_only
def projects_view(request):
    projects = Project.objects.filter(is_archived=False).select_related('responsible').prefetch_related('stages', 'floors').order_by('status', 'deadline')
    employees = Employee.objects.filter(is_active=True)

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'create':
            name = request.POST.get('name')
            description = request.POST.get('description', '')
            responsible_id = request.POST.get('responsible')
            deadline = request.POST.get('deadline')
            price_raw = request.POST.get('price', '0')
            price = float(price_raw) if price_raw else 0

            # Get stages from form
            stage_names = request.POST.getlist('stage_name[]')
            stage_prices = request.POST.getlist('stage_price[]')

            proj = Project.objects.create(
                name=name,
                description=description,
                price=price,
                responsible_id=responsible_id if responsible_id else None,
                deadline=deadline,
            )
            work_type = request.POST.get('work_type', 'stage')

            if work_type == 'stage':
                # Create stages
                for i, sname in enumerate(stage_names):
                    sname = sname.strip()
                    if sname:
                        stage_price = 0
                        try:
                            stage_price = float(stage_prices[i]) if i < len(stage_prices) and stage_prices[i] else 0
                        except (ValueError, TypeError):
                            stage_price = 0
                        ProjectStage.objects.create(project=proj, name=sname, price=stage_price, order=i)
            elif work_type == 'floor':
                # Create floors
                floor_count_raw = request.POST.get('floor_count', '0')
                floor_price_raw = request.POST.get('floor_price', '0')
                try:
                    floor_count = int(floor_count_raw) if floor_count_raw else 0
                    floor_price = float(floor_price_raw) if floor_price_raw else 0
                except (ValueError, TypeError):
                    floor_count = 0
                    floor_price = 0
                for fn in range(1, floor_count + 1):
                    ProjectFloor.objects.create(project=proj, floor_number=fn, price=floor_price)

            messages.success(request, 'Проект создан!')
        elif action == 'update':
            proj_id = request.POST.get('project_id')
            proj = get_object_or_404(Project, id=proj_id)
            proj.status = request.POST.get('status', proj.status)
            
            # Allow updating price if provided in edit form
            price_raw = request.POST.get('price')
            if price_raw is not None:
                proj.price = float(price_raw) if price_raw else 0
                
            proj.save()
            messages.success(request, 'Проект обновлён!')
        elif action == 'delete':
            proj_id = request.POST.get('project_id')
            Project.objects.filter(id=proj_id).delete()
            messages.success(request, 'Проект удалён!')
        elif action == 'send_revision':
            proj_id = request.POST.get('project_id')
            proj = get_object_or_404(Project, id=proj_id)
            if proj.status == 'completed' and not proj.is_archived:
                proj.revision_count += 1
                proj.status = 'in_progress'
                proj.save()
                # Restoring tasks for the employee
                proj.stages.all().update(is_completed=False, completed_by=None, completed_at=None)
                proj.floors.all().update(is_completed=False, completed_by=None, completed_at=None)
                messages.success(request, 'Проект отправлен на доработку!')
        elif action == 'add_stage':
            proj_id = request.POST.get('project_id')
            proj = get_object_or_404(Project, id=proj_id)
            stage_name = request.POST.get('stage_name', '').strip()
            if stage_name:
                last_order = proj.stages.count()
                ProjectStage.objects.create(project=proj, name=stage_name, order=last_order)
                messages.success(request, 'Этап добавлен!')
        elif action == 'delete_stage':
            stage_id = request.POST.get('stage_id')
            ProjectStage.objects.filter(id=stage_id).delete()
            messages.success(request, 'Этап удалён!')
        return redirect(request.META.get('HTTP_REFERER', 'projects'))

    context = {
        'projects': projects,
        'employees': employees,
        'tab': 'projects',
    }
    return render(request, 'bureau/projects.html', context)


# ─── Fines ───────────────────────────────────────────────────────────────────

@login_required
@admin_only
def fines_view(request):
    now = timezone.now()
    fine_year = int(request.GET.get('fine_year', now.year))
    fine_month = int(request.GET.get('fine_month', now.month))
    bonus_year = int(request.GET.get('bonus_year', now.year))
    bonus_month = int(request.GET.get('bonus_month', now.month))

    if request.method == 'POST':
        fine_year = int(request.POST.get('fine_year', fine_year))
        fine_month = int(request.POST.get('fine_month', fine_month))
        bonus_year = int(request.POST.get('bonus_year', bonus_year))
        bonus_month = int(request.POST.get('bonus_month', bonus_month))

    fines = Fine.objects.filter(
        date__year=fine_year, date__month=fine_month
    ).select_related('employee').order_by('-date')
    total_fines = fines.aggregate(total=Sum('amount'))['total'] or 0

    bonuses = Bonus.objects.filter(
        date__year=bonus_year, date__month=bonus_month
    ).select_related('employee').order_by('-date')
    total_bonuses = bonuses.aggregate(total=Sum('amount'))['total'] or 0

    employees = Employee.objects.filter(is_active=True)

    fine_amounts = dict(Fine.FINE_AMOUNTS)
    for ft in FineType.objects.all():
        fine_amounts[ft.code] = float(ft.amount)

    # Build DB name lookup for overridden system names
    db_ft_map = {ft.code: ft for ft in FineType.objects.all()}
    system_fine_types = []
    for code, label in Fine.FINE_TYPE_CHOICES:
        if code != 'manual':
            db_name = db_ft_map[code].name if code in db_ft_map else label
            system_fine_types.append({
                'code': code,
                'name': db_name,
                'amount': fine_amounts.get(code, 0)
            })

    system_codes = [c[0] for c in Fine.FINE_TYPE_CHOICES]
    custom_fine_types = FineType.objects.exclude(code__in=system_codes)

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'add':
            employee_id = request.POST.get('employee')
            fine_type = request.POST.get('fine_type')
            is_percent = request.POST.get('is_percent') == '1'
            percent_value = request.POST.get('percent_value')
            amount_raw = request.POST.get('amount', '')
            date = request.POST.get('date')
            reason = request.POST.get('reason', '')

            if is_percent and percent_value:
                emp = get_object_or_404(Employee, id=employee_id)
                base = float(emp.get_base_salary())
                amount = round(base * float(percent_value) / 100, 2)
            elif amount_raw:
                amount = float(amount_raw)
            else:
                try:
                    ft = FineType.objects.get(code=fine_type)
                    amount = float(ft.amount)
                except FineType.DoesNotExist:
                    amount = Fine.FINE_AMOUNTS.get(fine_type, 0)

            Fine.objects.create(
                employee_id=employee_id,
                fine_type=fine_type,
                is_percent=is_percent,
                percent_value=percent_value if is_percent else None,
                amount=amount,
                date=date or datetime.date.today(),
                reason=reason
            )
            messages.success(request, 'Штраф добавлен!')
        elif action == 'edit_fine':
            fine_id = request.POST.get('fine_id')
            amount = request.POST.get('amount')
            reason = request.POST.get('reason', '')
            try:
                fine = Fine.objects.get(id=fine_id)
                fine.amount = amount
                fine.reason = reason
                fine.save()
                messages.success(request, 'Штраф изменён!')
            except Fine.DoesNotExist:
                pass
        elif action == 'delete':
            fine_id = request.POST.get('fine_id')
            Fine.objects.filter(id=fine_id).delete()
            messages.success(request, 'Штраф удалён!')
        elif action == 'add_bonus':
            employee_id = request.POST.get('employee')
            bonus_type = request.POST.get('bonus_type', 'manual')
            is_percent = request.POST.get('is_percent') == '1'
            percent_value = request.POST.get('percent_value')
            amount_raw = request.POST.get('amount', '')
            date = request.POST.get('date')
            reason = request.POST.get('reason', '')

            # Compute amount
            if is_percent and percent_value:
                emp = get_object_or_404(Employee, id=employee_id)
                base = float(emp.get_base_salary())
                computed = round(base * float(percent_value) / 100, 2)
                amount = computed
            elif amount_raw:
                amount = float(amount_raw)
            else:
                # Try BonusType default
                try:
                    bt = BonusType.objects.get(code=bonus_type)
                    amount = float(bt.amount)
                except BonusType.DoesNotExist:
                    amount = 0

            Bonus.objects.create(
                employee_id=employee_id,
                bonus_type=bonus_type,
                is_percent=is_percent,
                percent_value=percent_value if is_percent else None,
                amount=amount,
                date=date or datetime.date.today(),
                reason=reason
            )
            messages.success(request, 'Бонус добавлен!')
        elif action == 'edit_bonus':
            bonus_id = request.POST.get('bonus_id')
            amount = request.POST.get('amount')
            reason = request.POST.get('reason', '')
            try:
                bonus = Bonus.objects.get(id=bonus_id)
                bonus.amount = amount
                bonus.reason = reason
                bonus.save()
                messages.success(request, 'Бонус изменён!')
            except Bonus.DoesNotExist:
                pass
        elif action == 'delete_bonus':
            bonus_id = request.POST.get('bonus_id')
            Bonus.objects.filter(id=bonus_id).delete()
            messages.success(request, 'Бонус удалён!')
        elif action == 'add_fine_type':
            name = request.POST.get('ft_name', '').strip()
            amount = request.POST.get('ft_amount', 0)
            if name:
                import re
                code = 'custom_' + re.sub(r'[^a-z0-9]', '_', name.lower())[:30]
                # Ensure unique code
                base_code = code
                counter = 1
                while FineType.objects.filter(code=code).exists():
                    code = f"{base_code}_{counter}"
                    counter += 1
                FineType.objects.create(code=code, name=name, amount=amount)
                messages.success(request, 'Вид штрафа добавлен!')
        elif action == 'edit_fine_type':
            ft_code = request.POST.get('ft_code')
            name = request.POST.get('ft_name', '').strip()
            amount = request.POST.get('ft_amount', 0)
            if ft_code:
                try:
                    ft = FineType.objects.get(code=ft_code)
                    if name:
                        ft.name = name
                    ft.amount = amount
                    ft.save()
                except FineType.DoesNotExist:
                    if name:
                        FineType.objects.create(code=ft_code, name=name, amount=amount)
                messages.success(request, 'Вид штрафа обновлён!')
        elif action == 'delete_fine_type':
            ft_code = request.POST.get('ft_code')
            if ft_code:
                FineType.objects.filter(code=ft_code).delete()
                messages.success(request, 'Вид штрафа сброшен/удалён!')
        # -- Bonus Types --
        elif action == 'add_bonus_type':
            import re
            name = request.POST.get('bt_name', '').strip()
            amount = request.POST.get('bt_amount', 0)
            if name:
                code = 'bonus_' + re.sub(r'[^a-z0-9]', '_', name.lower())[:30]
                base_code = code
                counter = 1
                while BonusType.objects.filter(code=code).exists():
                    code = f"{base_code}_{counter}"
                    counter += 1
                BonusType.objects.create(code=code, name=name, amount=amount)
                messages.success(request, 'Вид бонуса добавлен!')
        elif action == 'edit_bonus_type':
            bt_id = request.POST.get('bt_id')
            name = request.POST.get('bt_name', '').strip()
            amount = request.POST.get('bt_amount', 0)
            try:
                bt = BonusType.objects.get(id=bt_id)
                bt.name = name
                bt.amount = amount
                bt.save()
                messages.success(request, 'Вид бонуса обновлён!')
            except BonusType.DoesNotExist:
                pass
        elif action == 'delete_bonus_type':
            bt_id = request.POST.get('bt_id')
            BonusType.objects.filter(id=bt_id).delete()
            messages.success(request, 'Вид бонуса удалён!')
        return redirect(f'/fines/?fine_year={fine_year}&fine_month={fine_month}&bonus_year={bonus_year}&bonus_month={bonus_month}')

    months_ru = ['', 'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
                 'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь']



    bonus_types = BonusType.objects.all()

    context = {
        'fines': fines,
        'total_fines': total_fines,
        'bonuses': bonuses,
        'total_bonuses': total_bonuses,
        'employees': employees,
        'fine_types': system_fine_types,
        'custom_fine_types': custom_fine_types,
        'bonus_types': bonus_types,
        'fine_amounts': fine_amounts,
        'fine_year': fine_year,
        'fine_month': fine_month,
        'fine_month_name': months_ru[fine_month],
        'bonus_year': bonus_year,
        'bonus_month': bonus_month,
        'bonus_month_name': months_ru[bonus_month],
        'today_date': datetime.date.today(),
        'tab': 'fines',
    }
    return render(request, 'bureau/fines.html', context)


# ─── Reports ─────────────────────────────────────────────────────────────────

@login_required
@admin_only
def reports_view(request):
    now = timezone.now()
    year = int(request.GET.get('year', now.year))
    month = int(request.GET.get('month', now.month))

    employees = Employee.objects.filter(is_active=True)

    months_ru = ['', 'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
                 'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь']

    employee_stats = []
    total_hours_all = 0
    total_lates_all = 0
    total_fines_all = 0

    for emp in employees:
        attendances = Attendance.objects.filter(
            employee=emp, date__year=year, date__month=month
        )
        days_worked = attendances.exclude(status='absent').count()
        lates = attendances.filter(status='late').count()

        hours = 0
        for att in attendances:
            hours += att.get_hours_worked()

        fines_total = Fine.objects.filter(
            employee=emp, date__year=year, date__month=month
        ).aggregate(total=Sum('amount'))['total'] or 0

        bonus_total = Bonus.objects.filter(
            employee=emp, date__year=year, date__month=month
        ).aggregate(total=Sum('amount'))['total'] or 0

        net_salary = float(emp.get_base_salary()) - float(fines_total) + float(bonus_total)

        # Average monthly income across all months
        att_months = Attendance.objects.filter(employee=emp).dates('date', 'month')
        monthly_incomes = []
        for d in att_months:
            m_fines = Fine.objects.filter(employee=emp, date__year=d.year, date__month=d.month).aggregate(t=Sum('amount'))['t'] or 0
            m_bonus = Bonus.objects.filter(employee=emp, date__year=d.year, date__month=d.month).aggregate(t=Sum('amount'))['t'] or 0
            monthly_incomes.append(float(emp.get_base_salary()) - float(m_fines) + float(m_bonus))
        avg_income = round(sum(monthly_incomes) / len(monthly_incomes), 0) if monthly_incomes else float(emp.get_base_salary())

        # Employee average check-in this month
        emp_checkins = Attendance.objects.filter(employee=emp, date__year=year, date__month=month, check_in__isnull=False)
        emp_avg_checkin = None
        if emp_checkins.exists():
            total_seconds = sum(c.check_in.hour * 3600 + c.check_in.minute * 60 + c.check_in.second for c in emp_checkins)
            avg_s = total_seconds // emp_checkins.count()
            emp_avg_checkin = f"{avg_s // 3600:02d}:{(avg_s % 3600) // 60:02d}"

        total_hours_all += hours
        total_lates_all += lates
        total_fines_all += fines_total

        employee_stats.append({
            'employee': emp,
            'days_worked': days_worked,
            'hours_worked': round(hours),
            'lates': lates,
            'fines_total': fines_total,
            'bonus_total': bonus_total,
            'net_salary': net_salary,
            'avg_income': avg_income,
            'emp_avg_checkin': emp_avg_checkin,
        })

    all_checkins = Attendance.objects.filter(
        date__year=year, date__month=month, check_in__isnull=False
    )
    avg_checkin = None
    if all_checkins.exists():
        total_seconds = sum(
            a.check_in.hour * 3600 + a.check_in.minute * 60 + a.check_in.second
            for a in all_checkins
        )
        avg_s = total_seconds // all_checkins.count()
        avg_checkin = f"{avg_s // 3600:02d}:{(avg_s % 3600) // 60:02d}"

    completed_projects = Project.objects.filter(status='completed').count()
    total_days = Attendance.objects.filter(
        date__year=year, date__month=month
    ).exclude(status='absent').count()
    total_possible = employees.count() * 22
    attendance_pct = round(total_days / total_possible * 100) if total_possible else 0

    context = {
        'employee_stats': employee_stats,
        'total_hours_all': round(total_hours_all),  # Round to integer
        'total_lates_all': total_lates_all,
        'total_fines_all': total_fines_all,
        'avg_checkin': avg_checkin,
        'completed_projects': completed_projects,
        'attendance_pct': attendance_pct,
        'year': year,
        'month': month,
        'month_name': months_ru[month],
        'tab': 'reports',
    }
    return render(request, 'bureau/reports.html', context)

# ─── Employees ───────────────────────────────────────────────────────────────

@login_required
@admin_only
def employees_view(request):
    employees = Employee.objects.all().order_by('full_name')

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'add':
            full_name = request.POST.get('full_name')
            position = request.POST.get('position')
            salary = request.POST.get('salary', 0)
            phone = request.POST.get('phone', '')
            email = request.POST.get('email', '')
            hire_date = request.POST.get('hire_date')

            # Create User
            username = request.POST.get('username')
            password = request.POST.get('password')
            user_obj = None
            if username and password:
                if not User.objects.filter(username=username).exists():
                    user_obj = User.objects.create_user(username=username, password=password)
                else:
                    messages.error(request, 'Пользователь с таким логином уже существует')
                    return redirect('employees')

            Employee.objects.create(
                user=user_obj,
                full_name=full_name,
                position=position,
                salary_type=request.POST.get('salary_type', 'salary'),
                salary=request.POST.get('salary', 0) or 0,
                project_percent=request.POST.get('project_percent', 0) or 0,
                phone=phone,
                email=email,
                hire_date=hire_date or datetime.date.today(),
            )
            messages.success(request, 'Сотрудник добавлен!')
        
        elif action == 'toggle_active':
            emp_id = request.POST.get('employee_id')
            emp = get_object_or_404(Employee, id=emp_id)
            emp.is_active = not emp.is_active
            emp.save()
            if emp.user:
                emp.user.is_active = emp.is_active
                emp.user.save()
            messages.success(request, 'Статус сотрудника изменён!')

        elif action == 'edit':
            emp_id = request.POST.get('employee_id')
            emp = get_object_or_404(Employee, id=emp_id)
            emp.full_name = request.POST.get('full_name')
            emp.position = request.POST.get('position')
            emp.salary_type = request.POST.get('salary_type', 'salary')
            emp.salary = request.POST.get('salary', 0) or 0
            emp.project_percent = request.POST.get('project_percent', 0) or 0
            emp.phone = request.POST.get('phone', '')
            
            hire_date = request.POST.get('hire_date')
            if hire_date:
                emp.hire_date = hire_date
                
            emp.save()

            username = request.POST.get('username')
            password = request.POST.get('password')
            
            if emp.user:
                if username and username != emp.user.username:
                    if not User.objects.filter(username=username).exclude(id=emp.user.id).exists():
                        emp.user.username = username
                    else:
                        messages.error(request, 'Пользователь с таким логином уже существует')
                if password:
                    emp.user.set_password(password)
                emp.user.save()
            else:
                if username and password:
                    if not User.objects.filter(username=username).exists():
                        user_obj = User.objects.create_user(username=username, password=password)
                        emp.user = user_obj
                        emp.save()
                    else:
                        messages.error(request, 'Пользователь с таким логином уже существует, аккаунт не создан')

            messages.success(request, 'Данные сотрудника обновлены!')

        return redirect('employees')

    context = {
        'employees': employees,
        'positions': Employee.POSITION_CHOICES,
        'tab': 'employees',
    }
    return render(request, 'bureau/employees.html', context)


# ─── API ──────────────────────────────────────────────────────────────────────

def get_fine_amount_api(request):
    fine_type = request.GET.get('type', '')
    try:
        ft = FineType.objects.get(code=fine_type)
        amount = float(ft.amount)
    except FineType.DoesNotExist:
        amount = Fine.FINE_AMOUNTS.get(fine_type, 0)
    return JsonResponse({'amount': amount})
