"""
أمر إدارة وتشغيل النسخ الاحتياطي التلقائي يدوياً أو عبر مجدول مهام النظام
Usage:
    python manage.py run_auto_backup
    python manage.py run_auto_backup --force
    python manage.py run_auto_backup --create-manual
"""

from django.core.management.base import BaseCommand
from apps.core.backup.scheduler import get_auto_backup_scheduler
from apps.core.backup.service import BackupService


class Command(BaseCommand):
    help = 'تشغيل النسخ الاحتياطي التلقائي وفحص الجدولة وتطبيق سياسة الاحتفاظ'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force',
            action='store_true',
            help='إجبار النظام على أخذ نسخة تلقائية الآن بغض النظر عن موعد الاستحقاق'
        )
        parser.add_argument(
            '--create-manual',
            action='store_true',
            help='إنشاء نسخة احتياطية يدوية فورية'
        )

    def handle(self, *args, **options):
        if options['create_manual']:
            self.stdout.write(self.style.NOTICE("جاري إنشاء نسخة احتياطية يدوية..."))
            service = BackupService()
            res = service.create_backup(backup_type='manual', reason='تم الإنشاء عبر CLI')
            self.stdout.write(self.style.SUCCESS(f"تم إنشاء النسخة بنجاح: {res.get('filename')} ({res.get('size_formatted')})"))
            return

        force = options['force']
        scheduler = get_auto_backup_scheduler()
        self.stdout.write(self.style.NOTICE(f"فحص استحقاق النسخ الاحتياطي التلقائي (force={force})..."))
        
        result = scheduler.check_and_run_if_due(force=force)
        if result.get('ran'):
            self.stdout.write(self.style.SUCCESS(
                f"تم تنفيذ النسخة التلقائية بنجاح: {result.get('backup_file')} "
                f"({result.get('size_formatted')}). تم حذف {result.get('deleted_old_count', 0)} نسخ قديمة."
            ))
        else:
            if 'error' in result:
                self.stdout.write(self.style.ERROR(f"فشل النسخ: {result.get('error')}"))
            else:
                self.stdout.write(self.style.WARNING(f"لم يتم تشغيل النسخ: {result.get('reason')}"))
