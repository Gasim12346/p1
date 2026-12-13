import json
from decimal import Decimal
from datetime import datetime, date, timedelta
from functools import wraps
from urllib.parse import quote
from django.shortcuts import render, get_object_or_404, redirect
from django.http import JsonResponse, HttpResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.views.decorators.csrf import csrf_exempt
from django.db.models import Q, Count, Avg, Sum, Max, Min, ProtectedError

from apps.core.search_utils import build_smart_search_q, normalize_search_text
from apps.core.permissions import (
    is_super_admin_user, super_admin_required,
    is_admin_user, admin_access_required, admin_required,
    is_registrar_user, registrar_required,
    is_supervisor_user, is_instructor_user, get_user_instructor,
    has_permission, check_perm, check_institute_access
)
from training.models import (
    Institute, Instructor, SessionSubjectInstructor,
    Trainee, TraineeCategory, TraineeRelative, CourseCategory, Course, Subject,
    CourseSession, CourseEnrollment, TraineeSubjectGrade, DisciplineInfraction,
    CertificateSettings, MovementOrderSettings, SystemSettings, UserProfile, UserRole,
    has_trainee_passed_course,
    ActivityLog, ActivityAction, ActivityCategory, log_activity
)
from training.forms import (
    InstructorForm, TraineeForm, CourseForm, SubjectForm, CourseSessionForm,
    UserLoginForm, CourseCategoryForm, CertificateSettingsForm,
    MovementOrderSettingsForm, OFFICER_RANKS,
    SystemSettingsForm, UserCreateForm, UserEditForm, AdminLoginForm
)
from apps.reports.reports import (
    get_report_data, export_report_to_excel, get_default_date_range, get_sessions_subjects_summary
)
from apps.core.services import initialize_new_institute


@login_required
def trainees_list_view(request):
    """عرض قائمة الدارسين وإمكانية إضافة دارس جديد والبحث والتصفية"""
    if is_instructor_user(request.user) and not is_admin_user(request.user):
        messages.warning(request, 'حسابك مخصص لمعلم / هيئة التدريس، وصلاحياتك محصورة في صفحة رصد نتائج المواد المكلف بها فقط.')
        return redirect('training:results_center')

    if not has_permission(request.user, 'trainees', 'view'):
        messages.error(request, 'عفواً، حسابك لا يملك صلاحية استعراض سجل الدارسين.')
        return redirect('training:home')

    category_filter = request.GET.get('category', '').strip()
    search_query = request.GET.get('q', '').strip()

    if request.method == 'POST' and 'add_trainee' in request.POST:
        if not has_permission(request.user, 'trainees', 'add'):
            messages.error(request, 'عفواً، حسابك لا يملك صلاحية إضافة دارس جديد.')
            return redirect('training:trainees_list')

        form = TraineeForm(request.POST)
        if form.is_valid():
            military_num = form.cleaned_data['military_number']
            if Trainee.objects.filter(military_number=military_num).exists():
                messages.error(request, f'النمرة "{military_num}" مسجلة مسبقاً لدارس آخر! الرجاء استخدام نمرة فريدة.')
            elif Instructor.objects.filter(military_number=military_num).exists():
                messages.error(request, f'النمرة العسكرية "{military_num}" مسجلة مسبقاً في النظام كمعلم في هيئة التدريس! لا يجوز تكرار النمرة العسكرية بين الدارسين والمعلمين.')
            else:
                new_trainee = form.save(commit=False)
                if new_trainee.category == TraineeCategory.CIVILIAN:
                    new_trainee.force = ''
                    new_trainee.unit = ''
                if request.institute:
                    new_trainee.institute = request.institute
                new_trainee.save()
                form.save_relatives(new_trainee)
                log_activity(
                    request=request,
                    action_type=ActivityAction.CREATE,
                    action_category=ActivityCategory.TRAINEES,
                    description=f"إضافة دارس جديد: {new_trainee.name} (نمرة: {military_num})",
                    target_model="Trainee",
                    target_id=military_num
                )
                messages.success(request, f'تم حفظ بيانات الدارس "{form.cleaned_data["name"]}" بنجاح.')
                return redirect('training:trainees_list')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, error)
    else:
        form = TraineeForm()

    # الدارسون متاحون ومشاركون لجميع المعاهد مع حصر الدورات بحسب المعهد
    trainees = Trainee.objects.all().prefetch_related('relatives')
    if request.institute:
        trainees = trainees.annotate(
            inst_courses_count=Count('enrollments', filter=Q(enrollments__session__institute=request.institute, enrollments__is_dropped=False), distinct=True)
        )
    else:
        trainees = trainees.annotate(
            inst_courses_count=Count('enrollments', filter=Q(enrollments__is_dropped=False), distinct=True)
        )

    if category_filter in [TraineeCategory.OFFICER, TraineeCategory.NCO, TraineeCategory.SOLDIER, TraineeCategory.CIVILIAN]:
        trainees = trainees.filter(category=category_filter)

    if search_query:
        search_filter = build_smart_search_q(search_query, [
            'name',
            'military_number',
            'unit',
            'force',
            'phone',
            'residence_state',
            'residence_city',
            'residence_neighborhood',
        ])
        norm_digits = normalize_search_text(search_query)
        if norm_digits.isdigit():
            search_filter |= Q(batch=int(norm_digits))
        trainees = trainees.filter(search_filter).distinct()

    base_trainees = Trainee.objects.all()
    counts = {
        'all': base_trainees.count(),
        'officer': base_trainees.filter(category=TraineeCategory.OFFICER).count(),
        'nco': base_trainees.filter(category=TraineeCategory.NCO).count(),
        'soldier': base_trainees.filter(category=TraineeCategory.SOLDIER).count(),
        'civilian': base_trainees.filter(category=TraineeCategory.CIVILIAN).count(),
    }

    context = {
        'trainees': trainees,
        'form': form,
        'category_filter': category_filter,
        'search_query': search_query,
        'counts': counts,
    }
    return render(request, 'training/trainees_list.html', context)


@login_required
def trainee_autocomplete_api(request):
    """واجهة برمجية للإكمال التلقائي الذكي في صفحة سجل وبيانات الدارسين."""
    if not has_permission(request.user, 'trainees', 'view'):
        return JsonResponse({'results': []}, status=403)

    q = (request.GET.get('q') or '').strip()
    if not q:
        return JsonResponse({'results': []})

    category_filter = (request.GET.get('category') or '').strip()
    trainees = Trainee.objects.all()
    if getattr(request, 'institute', None):
        trainees = trainees.filter(Q(institute=request.institute) | Q(institute__isnull=True))

    if category_filter in [TraineeCategory.OFFICER, TraineeCategory.NCO, TraineeCategory.SOLDIER, TraineeCategory.CIVILIAN]:
        trainees = trainees.filter(category=category_filter)

    search_filter = build_smart_search_q(q, [
        'name',
        'military_number',
        'unit',
        'force',
        'phone',
    ])
    norm_digits = normalize_search_text(q)
    if norm_digits.isdigit():
        search_filter |= Q(batch=int(norm_digits))

    matches = list(trainees.filter(search_filter).distinct().order_by('name'))
    if norm_digits and any(ch.isdigit() for ch in norm_digits):
        matches.sort(key=lambda t: (
            0 if (t.military_number or '') == norm_digits else
            1 if (t.military_number or '').startswith(norm_digits) else
            2 if norm_digits in (t.military_number or '') else 3,
            t.name or '',
        ))
    results = []
    for t in matches:
        results.append({
            'military_number': t.military_number,
            'name': t.name,
            'category': t.category,
            'category_label': t.get_category_display(),
            'unit': t.unit or '',
            'force': t.force or '',
            'transcript_url': reverse('training:trainee_transcript', args=[t.military_number]),
        })
    return JsonResponse({'results': results})


@check_perm('trainees', 'edit')
def trainee_edit_view(request, military_number):
    """تعديل بيانات الدارس"""
    trainee = get_object_or_404(Trainee, military_number=military_number)
    check_institute_access(request, trainee)
    if not has_permission(request.user, 'trainees', 'edit'):
        raise PermissionDenied("إجراء محظور: حسابك لا يملك صلاحية تعديل بيانات الدارسين في المنظومة.")

    if request.method == 'POST':
        form = TraineeForm(request.POST, instance=trainee)
        form.fields['military_number'].disabled = True
        if form.is_valid():
            updated_trainee = form.save(commit=False)
            if updated_trainee.category == TraineeCategory.CIVILIAN:
                updated_trainee.force = ''
                updated_trainee.unit = ''
            updated_trainee.save()
            form.save_relatives(updated_trainee)
            log_activity(
                request=request,
                action_type=ActivityAction.UPDATE,
                action_category=ActivityCategory.TRAINEES,
                description=f"تعديل بيانات الدارس: {updated_trainee.name} (نمرة: {updated_trainee.military_number})",
                target_model="Trainee",
                target_id=updated_trainee.military_number
            )
            messages.success(request, f'تم تحديث بيانات الدارس "{trainee.name}" بنجاح.')
            return redirect('training:trainees_list')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, error)
    else:
        form = TraineeForm(instance=trainee)
        form.fields['military_number'].disabled = True

    return render(request, 'training/trainee_edit.html', {
        'form': form,
        'trainee': trainee,
    })


@check_perm('trainees', 'delete')
def trainee_delete_view(request, military_number):
    """حذف دارس مع الحماية الصارمة من حذف الدارسين المسجلين بدورات أو شهادات"""
    trainee = get_object_or_404(Trainee, military_number=military_number)
    check_institute_access(request, trainee)
    if not has_permission(request.user, 'trainees', 'delete'):
        raise PermissionDenied("إجراء محظور: حسابك لا يملك صلاحية حذف الدارسين في المنظومة.")

    has_enrollments = trainee.enrollments.exists()
    enrollments_count = trainee.enrollments.count()

    if request.method == 'POST':
        if has_enrollments:
            messages.error(
                request,
                f'إجراء محظور: لا يمكن حذف الدارس "{trainee.name}" نظراً لوجود دورات تدريبية وسجلات نتائج وشهادات معتمدة مسجلة له ({enrollments_count} دورة)! لحماية السجلات التاريخية، يمكنك تعديل بياناته فقط.'
            )
            return redirect('training:trainees_list')
        try:
            name = trainee.name
            mil_num = trainee.military_number
            trainee.delete()
            log_activity(
                request=request,
                action_type=ActivityAction.DELETE,
                action_category=ActivityCategory.TRAINEES,
                description=f"حذف الدارس: {name} (نمرة: {mil_num})",
                target_model="Trainee",
                target_id=mil_num
            )
            messages.success(request, f'تم حذف الدارس "{name}" بنجاح.')
        except ProtectedError:
            messages.error(request, f'تعذر حذف الدارس "{trainee.name}" لوجود سجلات أكاديمية مرتبطة به في النظام.')
        return redirect('training:trainees_list')

    return render(request, 'training/trainee_confirm_delete.html', {
        'trainee': trainee,
        'has_enrollments': has_enrollments,
        'enrollments_count': enrollments_count,
    })


# ==========================================
# القسم 3: الدورات ومفرداتها وموادها
# ==========================================


@login_required
def trainee_transcript_view(request, military_number):
    """السجل الأكاديمي التاريخي لدارس محدد معزولاً بحسب المعهد الحالي مع دعم الاسترجاع كـ JSON"""
    if not (has_permission(request.user, 'trainees', 'view') or has_permission(request.user, 'trainees', 'export')):
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('format') == 'json':
            return JsonResponse({'success': False, 'message': 'عفواً، حسابك لا يملك صلاحية استعراض السجل الأكاديمي للدارس.'}, status=403)
        messages.error(request, 'عفواً، حسابك لا يملك صلاحية استعراض السجل الأكاديمي للدارس.')
        return redirect('training:home')
    trainee = get_object_or_404(Trainee, military_number=military_number)
    enrollments = trainee.enrollments.filter(is_dropped=False)
    if request.institute:
        enrollments = enrollments.filter(session__institute=request.institute)
    enrollments = enrollments.select_related(
        'session', 'session__course', 'session__course__category'
    ).prefetch_related('grades__subject').order_by('-session__start_date')

    # دعم طلب البيانات عبر JSON لفتح سجل دورات الدارس مباشرة في نافذة منبثقة
    from apps.placement_exams.models import PlacementExamCandidate, PlacementExamStatus
    placement_attempts = trainee.placement_exam_attempts.select_related('order').filter(
        order__status=PlacementExamStatus.APPROVED
    ).order_by('-order__exam_date')
    if request.institute:
        placement_attempts = placement_attempts.filter(order__institute=request.institute)

    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.GET.get('format') == 'json':
        courses_data = []
        for en in enrollments:
            courses_data.append({
                'id': en.id,
                'course_name': en.session.course.name,
                'category_name': en.session.course.category.name,
                'session_code': en.session.session_code,
                'start_date': en.session.start_date.strftime('%Y-%m-%d') if en.session.start_date else '',
                'end_date': en.session.end_date.strftime('%Y-%m-%d') if en.session.end_date else '',
                'current_rank': en.current_rank,
                'current_unit': '' if trainee.category == TraineeCategory.CIVILIAN else en.current_unit,
                'total_score': float(en.total_score or 0.0),
                'total_possible': float(en.session.total_possible_score or 0.0),
                'percentage': float(en.percentage or 0.0),
                'grade_label': en.grade_label or '',
                'is_graded': en.is_graded,
                'has_complete_data': en.has_complete_data_and_grades,
                'cert_url': reverse('training:certificate', args=[en.id]),
                'cert_basic_url': reverse('training:certificate_detailed', args=[en.id]),
                'movement_order_url': '' if trainee.category == TraineeCategory.CIVILIAN else reverse('training:movement_order', args=[en.id]),
                'cert_advanced_url': reverse('training:certificate_detailed', args=[en.id]),
            })
        placement_data = []
        for p in placement_attempts:
            placement_data.append({
                'id': p.id,
                'order_code': p.order.order_code,
                'exam_date': p.order.exam_date.strftime('%Y-%m-%d') if p.order.exam_date else '',
                'subject': p.order.subject_name,
                'total_score': float(p.total_score or 0.0),
                'percentage': float(p.percentage or 0.0),
                'grade_label': p.grade_label,
                'is_passed': p.is_passed,
                'sheet_url': reverse('training:placement_results_sheet', args=[p.order.id]),
            })
        cand_rank = ''
        try:
            cand_rank = PlacementExamCandidate.objects.filter(
                military_number_snapshot=str(trainee.military_number)
            ).exclude(rank_snapshot='').values_list('rank_snapshot', flat=True).last() or ''
        except Exception:
            pass
        rank_display = courses_data[0]['current_rank'] if courses_data else (trainee.rank or cand_rank or ('ملازم' if trainee.category == 'officer' else 'رقيب'))

        return JsonResponse({
            'success': True,
            'name': trainee.name,
            'military_number': trainee.military_number,
            'rank': rank_display,
            'unit': '' if trainee.category == TraineeCategory.CIVILIAN else trainee.unit,
            'force': '' if trainee.category == TraineeCategory.CIVILIAN else trainee.force,
            'category': trainee.category,
            'category_display': trainee.get_category_display(),
            'total_courses': len(courses_data),
            'full_transcript_url': reverse('training:trainee_transcript', args=[trainee.military_number]),
            'courses': courses_data,
            'placement_exams': placement_data,
        })

    return render(request, 'training/trainee_transcript.html', {
        'trainee': trainee,
        'enrollments': enrollments,
        'placement_attempts': placement_attempts,
    })


@login_required
def trainee_quick_add_api(request):
    """إضافة دارس جديد في النظام وربطه بقاعدة البيانات الفعلية للدارسين عبر AJAX"""
    if not (
        has_permission(request.user, 'trainees', 'add') or
        has_permission(request.user, 'sessions', 'add') or
        has_permission(request.user, 'sessions', 'edit') or
        has_permission(request.user, 'sessions', 'enroll') or
        has_permission(request.user, 'placement_exams', 'add') or
        has_permission(request.user, 'placement_exams', 'edit')
    ):
        return JsonResponse({'success': False, 'error': 'عفواً، حسابك لا يملك صلاحية تسجيل دارس جديد.'}, status=403)

    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'طريقة الطلب غير مدعومة.'}, status=405)

    try:
        data = json.loads(request.body.decode('utf-8'))
    except Exception:
        data = request.POST

    mil = str(data.get('military_number', '')).strip()
    name = str(data.get('name') or data.get('full_name') or '').strip()
    category = str(data.get('category', 'officer')).strip() or 'officer'
    rank = str(data.get('rank', '')).strip()
    profession = str(data.get('profession', '')).strip()
    staff_status = str(data.get('staff_status', '')).strip()
    force = str(data.get('force', '')).strip()
    unit = str(data.get('unit', '')).strip()
    batch_val = data.get('batch')
    phone = str(data.get('phone', '')).strip()
    residence_state = str(data.get('residence_state', '')).strip()
    residence_city = str(data.get('residence_city', '')).strip()
    residence_neighborhood = str(data.get('residence_neighborhood', '')).strip()
    residence_block = str(data.get('residence_block', '')).strip()
    residence_house_number = str(data.get('residence_house_number', '')).strip()

    if not mil or not name:
        return JsonResponse({'success': False, 'error': 'الرقم العسكري واسم الدارس مطلوبان.'}, status=400)

    if not mil.isdigit():
        return JsonResponse({'success': False, 'error': 'النمرة العسكرية يجب أن تتكون من أرقام فقط.'}, status=400)

    if Trainee.objects.filter(military_number=mil).exists():
        return JsonResponse({'success': False, 'error': f'النمرة "{mil}" مسجلة مسبقاً لدارس آخر في النظام!'}, status=400)

    if Instructor.objects.filter(military_number=mil).exists():
        return JsonResponse({'success': False, 'error': f'النمرة العسكرية "{mil}" مسجلة مسبقاً كمعلم في هيئة التدريس! لا يجوز تكرار النمرة بين الدارسين والمعلمين.'}, status=400)

    try:
        batch_num = int(batch_val) if batch_val not in [None, '', 'null'] else None
    except (ValueError, TypeError):
        batch_num = None

    STAFF_QUALIFIED_RANKS = ['رائد', 'مقدم', 'عقيد', 'عميد', 'لواء', 'فريق', 'فريق أول']
    if category != 'officer' or rank not in STAFF_QUALIFIED_RANKS:
        staff_status = ''
    if category == TraineeCategory.CIVILIAN:
        force = ''
        unit = ''

    institute = getattr(request, 'institute', None) or Institute.objects.first()

    trainee = Trainee.objects.create(
        military_number=mil,
        name=name,
        category=category,
        batch=batch_num,
        phone=phone,
        force=force,
        unit=unit,
        profession=profession,
        staff_status=staff_status,
        residence_state=residence_state,
        residence_city=residence_city,
        residence_neighborhood=residence_neighborhood,
        residence_block=residence_block,
        residence_house_number=residence_house_number,
        institute=institute,
    )

    relatives_data = data.get('relatives', [])
    if isinstance(relatives_data, list):
        for i, rel in enumerate(relatives_data[:4], start=1):
            if isinstance(rel, dict):
                r_name = str(rel.get('name', '')).strip()
                r_kinship = str(rel.get('kinship', '')).strip()
                r_phone = str(rel.get('phone', '')).strip()
                r_address = str(rel.get('address', '')).strip()
                if any([r_name, r_kinship, r_phone, r_address]):
                    TraineeRelative.objects.create(
                        trainee=trainee,
                        order=i,
                        name=r_name,
                        kinship=r_kinship,
                        phone=r_phone,
                        address=r_address
                    )

    log_activity(
        request=request,
        action_type=ActivityAction.CREATE,
        action_category=ActivityCategory.TRAINEES,
        description=f"إضافة دارس جديد: {trainee.name} (نمرة: {mil})",
        target_model="Trainee",
        target_id=mil
    )

    return JsonResponse({
        'success': True,
        'message': f'تم حفظ بيانات الدارس "{trainee.name}" بنجاح.',
        'trainee': {
            'military_number': trainee.military_number,
            'name': trainee.name,
            'category': trainee.category,
            'category_display': trainee.get_category_display(),
            'rank': rank,
            'force': trainee.force,
            'unit': trainee.unit,
            'profession': trainee.profession,
            'staff_status': trainee.staff_status,
            'batch': trainee.batch,
            'phone': trainee.phone,
        }
    })


# =====================================================================
# القسم 6: تسجيل الدخول والخروج (Authentication)
# =====================================================================


