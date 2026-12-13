from urllib.parse import quote
from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.deprecation import MiddlewareMixin
from apps.core.models import get_active_institutes_cached
from .models import UserRole


class InstituteMiddleware(MiddlewareMixin):
    """
    طبقة وسيطة لتحديد المعهد النشط في كل طلب، ودعم تصفح وتبديل المعاهد للسوبر أدمن.
    """
    def process_request(self, request):
        request.institute = None
        request.is_super_admin = False
        request.super_admin_switched = False

        if request.user.is_authenticated:
            profile = getattr(request.user, 'profile', None)
            is_super = bool(request.user.is_superuser or (profile and profile.role == UserRole.SUPER_ADMIN))
            request.is_super_admin = is_super

            institutes = get_active_institutes_cached()
            inst_map = {inst.id: inst for inst in institutes}

            if is_super:
                active_id = request.session.get('active_institute_id')
                if active_id:
                    inst = inst_map.get(active_id)
                    if inst:
                        request.institute = inst
                        request.super_admin_switched = True
                    else:
                        request.session.pop('active_institute_id', None)
                        request.institute = None
                else:
                    request.institute = None
            else:
                if profile and profile.institute_id and profile.institute_id in inst_map:
                    request.institute = inst_map[profile.institute_id]
                else:
                    request.institute = institutes[0] if institutes else None


class ForcePasswordChangeMiddleware(MiddlewareMixin):
    """
    إلزام المستخدمين ذوي الحسابات الجديدة بتغيير كلمة المرور قبل الوصول لبقية صفحات النظام.
    """
    def process_request(self, request):
        if not request.user.is_authenticated:
            return None

        profile = getattr(request.user, 'profile', None)
        if not profile or not profile.must_change_password:
            return None

        path = request.path or ''
        static_url = getattr(settings, 'STATIC_URL', '/static/') or '/static/'
        media_url = getattr(settings, 'MEDIA_URL', '/media/') or '/media/'
        if path.startswith(static_url) or path.startswith(media_url):
            return None

        allowed_paths = {
            reverse('training:force_password_change'),
            reverse('training:logout'),
            reverse('training:admin_logout'),
            reverse('training:super_admin_logout'),
        }
        if path in allowed_paths:
            return None

        change_url = reverse('training:force_password_change')
        if request.method == 'GET' and path and path != '/':
            return redirect(f"{change_url}?next={quote(request.get_full_path())}")
        return redirect(change_url)
