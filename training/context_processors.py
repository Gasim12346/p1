from .models import SystemSettings, UserRole, Institute
from apps.core.models import get_active_institutes_cached
from apps.core.lookups import get_active_lookups_dict
from apps.core.permissions import (
    get_user_permissions_matrix,
    is_admin_user,
    is_registrar_user,
    is_supervisor_user,
    is_instructor_user,
)


def system_settings_processor(request):
    """توفير إعدادات وهوية وألوان النظام وحالة صلاحيات المستخدمين وسياق المعهد لجميع القوالب تلقائياً"""
    active_inst = getattr(request, 'institute', None)
    is_super_admin = getattr(request, 'is_super_admin', False)
    super_admin_switched = getattr(request, 'super_admin_switched', False)

    try:
        settings = SystemSettings.get_settings(institute=active_inst)
    except Exception:
        settings = None

    is_admin = False
    is_registrar = False
    is_supervisor = False
    is_instructor = False
    user_role = None
    current_instructor = None
    user_perms = get_user_permissions_matrix(getattr(request, 'user', None))

    # أذونات مربعات الاختيار المستنتجة من المصفوفة الديناميكية الفعلية
    can_manage_users = False
    can_view = False
    can_add = False
    can_edit = False
    can_delete = False
    can_grade = False
    can_approve_results = False

    if hasattr(request, 'user') and request.user.is_authenticated:
        user = request.user
        is_admin = is_admin_user(user)
        is_registrar = is_registrar_user(user)
        is_supervisor = is_supervisor_user(user)
        is_instructor = is_instructor_user(user)

        trainees_p = user_perms.get('trainees', {})
        courses_p = user_perms.get('courses', {})
        sessions_p = user_perms.get('sessions', {})
        grades_p = user_perms.get('grades', {})
        reports_p = user_perms.get('reports', {})
        certs_p = user_perms.get('certificates', {})
        mov_p = user_perms.get('movement_orders', {})
        disc_p = user_perms.get('discipline', {})
        place_p = user_perms.get('placement_exams', {})
        inst_p = user_perms.get('instructors', {})
        users_p = user_perms.get('users', {})
        settings_p = user_perms.get('settings', {})

        can_manage_users = bool(
            is_admin and (
                user.is_superuser or
                users_p.get('permissions') or
                settings_p.get('edit') or
                (hasattr(user, 'profile') and user.profile.can_manage_users)
            )
        )
        can_view = bool(
            trainees_p.get('view') or courses_p.get('view') or sessions_p.get('view') or
            grades_p.get('view') or reports_p.get('view') or certs_p.get('view') or
            mov_p.get('view') or disc_p.get('view') or place_p.get('view') or inst_p.get('view')
        )
        can_add = bool(
            trainees_p.get('add') or courses_p.get('add') or sessions_p.get('add') or
            sessions_p.get('enroll') or place_p.get('add') or inst_p.get('add')
        )
        can_edit = bool(
            trainees_p.get('edit') or courses_p.get('edit') or sessions_p.get('edit') or
            place_p.get('edit') or place_p.get('confirm') or inst_p.get('edit')
        )
        can_delete = bool(
            trainees_p.get('delete') or courses_p.get('delete') or sessions_p.get('delete') or
            disc_p.get('delete') or place_p.get('delete') or inst_p.get('delete')
        )
        can_grade = bool(grades_p.get('entry') or place_p.get('grade'))
        can_approve_results = bool(grades_p.get('approve') or place_p.get('approve'))

        if hasattr(user, 'profile'):
            user_role = user.profile.role
            if is_instructor or user.profile.instructor_id:
                current_instructor = user.profile.get_instructor()

    all_institutes = None
    if is_super_admin:
        try:
            all_institutes = get_active_institutes_cached()
        except Exception:
            all_institutes = None

    active_lookups = {}
    if hasattr(request, 'user') and request.user.is_authenticated:
        try:
            active_lookups = get_active_lookups_dict(institute=active_inst)
        except Exception:
            active_lookups = {}

    return {
        'system_settings': settings,
        'active_institute': active_inst,
        'active_lookups': active_lookups,
        'is_super_admin': is_super_admin,
        'super_admin_switched': super_admin_switched,
        'all_institutes': all_institutes,
        'is_admin': is_admin,
        'is_registrar': is_registrar,
        'is_supervisor': is_supervisor,
        'is_instructor': is_instructor,
        'user_role': user_role,
        'current_instructor': current_instructor,
        'user_perms': user_perms,
        'can_manage_users': can_manage_users,
        'can_view': can_view,
        'can_add': can_add,
        'can_edit': can_edit,
        'can_delete': can_delete,
        'can_grade': can_grade,
        'can_approve_results': can_approve_results,
    }
