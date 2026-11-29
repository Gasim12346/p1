"""
واجهات ومسارات النسخ الاحتياطي والاستعادة والتصدير (Admin Backup Views)
========================================================================
- جميع المسارات محمية بالكامل بصلاحيات مدير النظام فقط عبر @admin_access_required.
- دعم العمل عبر طلبات AJAX الفورية مع مؤشرات التحميل وطلبات POST التقليدية.
- استعادة البيانات مع نظام الأمان والتراجع الآلي والتنبيهات التحذيرية.
- تصدير بيانات الجداول المخصصة بصيغتي CSV و JSON.
"""

import json
import logging
from django.contrib import messages
from django.http import JsonResponse, FileResponse, Http404, HttpResponseBadRequest
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_POST, require_http_methods

from apps.core.permissions import admin_access_required
from .backup.service import BackupService, BackupError, RestoreError
from .backup.storage import get_storage_provider
from .backup.scheduler import get_auto_backup_scheduler

logger = logging.getLogger('training')


def _is_ajax(request) -> bool:
    """التحقق مما إذا كان الطلب مرسلاً عبر Fetch / XMLHttpRequest"""
    return (
        request.headers.get('x-requested-with') == 'XMLHttpRequest' or
        'application/json' in request.headers.get('Accept', '')
    )


@admin_access_required
def admin_backup_list_api_view(request):
    """جلب قائمة النسخ الاحتياطية وإحصائيات وسيط التخزين وإعدادات الجدولة بصيغة JSON"""
    try:
        storage = get_storage_provider()
        scheduler = get_auto_backup_scheduler()
        service = BackupService(storage)

        backups = storage.list_backups()
        stats = storage.get_stats()
        schedule_config = scheduler.get_config()
        available_tables = service.get_available_tables_for_export()

        return JsonResponse({
            'success': True,
            'backups': backups,
            'stats': stats,
            'schedule': schedule_config,
            'tables': available_tables,
        })
    except Exception as e:
        logger.error(f"خطأ في جلب بيانات النسخ الاحتياطي: {e}")
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@admin_access_required
@require_POST
def admin_backup_create_view(request):
    """إنشاء نسخة احتياطية فورية لقاعدة البيانات (يدوية)"""
    try:
        service = BackupService()
        result = service.create_backup(
            backup_type='manual',
            user=request.user,
            reason='نسخة يدوية تم إنشاؤها من لوحة القيادة'
        )

        success_msg = f"تم إنشاء النسخة الاحتياطية بنجاح: {result.get('filename')} بحجم {result.get('size_formatted')}."
        
        if _is_ajax(request):
            return JsonResponse({
                'success': True,
                'message': success_msg,
                'backup': result,
            })

        messages.success(request, success_msg)
        return redirect(f"{reverse('training:admin_dashboard')}#pane-backups")
    except Exception as e:
        logger.error(f"فشل إنشاء النسخة الاحتياطية: {e}")
        err_msg = f"تعذر إنشاء النسخة الاحتياطية: {str(e)}"
        
        if _is_ajax(request):
            return JsonResponse({'success': False, 'error': err_msg}, status=500)

        messages.error(request, err_msg)
        return redirect(f"{reverse('training:admin_dashboard')}#pane-backups")


@admin_access_required
@require_POST
def admin_backup_restore_view(request):
    """
    استعادة قاعدة البيانات من نسخة محفوظة أو من ملف مرفوع:
    تأخذ نسخة أمان مؤقتة إلزامياً قبل الاستبدال وتتراجع آلياً في حال الفشل.
    """
    filename = request.POST.get('filename', '').strip()
    uploaded_file = request.FILES.get('backup_file')

    if not filename and not uploaded_file:
        err_msg = "لم يتم تحديد نسخة للاستعادة أو رفع ملف صالح."
        if _is_ajax(request):
            return JsonResponse({'success': False, 'error': err_msg}, status=400)
        messages.error(request, err_msg)
        return redirect(f"{reverse('training:admin_dashboard')}#pane-backups")

    try:
        service = BackupService()
        result = service.restore_backup(
            filename=filename if not uploaded_file else None,
            uploaded_file=uploaded_file,
            user=request.user
        )

        safety_note = ""
        if result.get('safety_backup'):
            safety_note = f" (تم الاحتفاظ بنسخة أمان مؤقتة باسم: {result.get('safety_backup')})"

        success_msg = f"تمت استعادة قاعدة البيانات بنجاح تام من النسخة: {result.get('filename')}{safety_note}."

        if _is_ajax(request):
            return JsonResponse({
                'success': True,
                'message': success_msg,
                'result': result,
            })

        messages.success(request, success_msg)
        return redirect(f"{reverse('training:admin_dashboard')}#pane-backups")
    except RestoreError as re:
        logger.error(f"خطأ أثناء استعادة النسخة: {re}")
        err_msg = str(re)
        if _is_ajax(request):
            return JsonResponse({'success': False, 'error': err_msg}, status=500)
        messages.error(request, err_msg)
        return redirect(f"{reverse('training:admin_dashboard')}#pane-backups")
    except Exception as e:
        logger.error(f"استثناء غير متوقع أثناء الاستعادة: {e}")
        err_msg = f"فشلت عملية الاستعادة: {str(e)}"
        if _is_ajax(request):
            return JsonResponse({'success': False, 'error': err_msg}, status=500)
        messages.error(request, err_msg)
        return redirect(f"{reverse('training:admin_dashboard')}#pane-backups")


@admin_access_required
def admin_backup_download_view(request, filename):
    """تنزيل ملف النسخة الاحتياطية مباشرة إلى جهاز المستخدم"""
    try:
        storage = get_storage_provider()
        file_path = storage.get_file_path(filename)
        
        response = FileResponse(
            open(file_path, 'rb'),
            as_attachment=True,
            filename=file_path.name
        )
        return response
    except FileNotFoundError:
        raise Http404("ملف النسخة الاحتياطية غير موجود.")
    except Exception as e:
        logger.error(f"خطأ أثناء تنزيل النسخة {filename}: {e}")
        messages.error(request, f"تعذر تنزيل الملف: {e}")
        return redirect(f"{reverse('training:admin_dashboard')}#pane-backups")


@admin_access_required
@require_POST
def admin_backup_delete_view(request, filename):
    """حذف ملف نسخة احتياطية من التخزين"""
    try:
        service = BackupService()
        success = service.delete_backup(filename, user=request.user)

        if success:
            msg = f"تم حذف النسخة الاحتياطية '{filename}' بنجاح."
            if _is_ajax(request):
                return JsonResponse({'success': True, 'message': msg})
            messages.success(request, msg)
        else:
            msg = f"تعذر حذف النسخة الاحتياطية '{filename}'."
            if _is_ajax(request):
                return JsonResponse({'success': False, 'error': msg}, status=400)
            messages.error(request, msg)

        return redirect(f"{reverse('training:admin_dashboard')}#pane-backups")
    except Exception as e:
        logger.error(f"خطأ أثناء حذف النسخة {filename}: {e}")
        err_msg = f"حدث خطأ أثناء محاولة الحذف: {e}"
        if _is_ajax(request):
            return JsonResponse({'success': False, 'error': err_msg}, status=500)
        messages.error(request, err_msg)
        return redirect(f"{reverse('training:admin_dashboard')}#pane-backups")


@admin_access_required
@require_POST
def admin_backup_settings_view(request):
    """تحديث إعدادات النسخ الاحتياطي التلقائي (تفعيل/تعطيل، التكرار، سياسة الاحتفاظ)"""
    try:
        scheduler = get_auto_backup_scheduler()
        
        is_enabled = request.POST.get('is_enabled') in ('true', '1', 'on', True)
        frequency = request.POST.get('frequency', 'daily').lower()
        if frequency not in ('daily', 'weekly'):
            frequency = 'daily'

        try:
            retention_count = int(request.POST.get('retention_count', 7))
            if retention_count < 1 or retention_count > 50:
                retention_count = 7
        except (ValueError, TypeError):
            retention_count = 7

        updated = scheduler.save_config({
            'is_enabled': is_enabled,
            'frequency': frequency,
            'retention_count': retention_count,
        })

        # فحص فوري إذا تم التفعيل وكان مستحقاً
        if is_enabled:
            scheduler.check_and_run_if_due()

        msg = "تم حفظ إعدادات النسخ الاحتياطي التلقائي بنجاح."
        if _is_ajax(request):
            return JsonResponse({'success': True, 'message': msg, 'config': updated})

        messages.success(request, msg)
        return redirect(f"{reverse('training:admin_dashboard')}#pane-backups")
    except Exception as e:
        logger.error(f"خطأ أثناء تحديث إعدادات الجدولة: {e}")
        err_msg = f"فشل حفظ الإعدادات: {e}"
        if _is_ajax(request):
            return JsonResponse({'success': False, 'error': err_msg}, status=500)
        messages.error(request, err_msg)
        return redirect(f"{reverse('training:admin_dashboard')}#pane-backups")


@admin_access_required
@require_http_methods(["GET", "POST"])
def admin_backup_table_export_view(request):
    """تصدير بيانات جدول محدد يختاره الأدمن بصيغة CSV أو JSON وتنزيله مباشرة"""
    table_name = request.GET.get('table') or request.POST.get('table', '').strip()
    export_format = request.GET.get('format') or request.POST.get('format', 'csv').lower()

    if not table_name:
        return HttpResponseBadRequest("يرجى تحديد اسم الجدول المطلوب تصديره.")

    try:
        service = BackupService()
        return service.export_table(table_name=table_name, export_format=export_format)
    except ValueError as ve:
        messages.error(request, str(ve))
        return redirect(f"{reverse('training:admin_dashboard')}#pane-backups")
    except Exception as e:
        logger.error(f"خطأ أثناء تصدير الجدول {table_name}: {e}")
        messages.error(request, f"فشل تصدير بيانات الجدول: {e}")
        return redirect(f"{reverse('training:admin_dashboard')}#pane-backups")
