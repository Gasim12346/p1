"""
الجدولة الذكية للنسخ الاحتياطي وسياسة الاحتفاظ (Local-First Backup Scheduler & Retention)
========================================================================================
- مصمم خصيصاً للبيئات المحلية (Local-First) وتطبيقات سطح المكتب/الشبكة الداخلية.
- يتحقق عند بدء تشغيل التطبيق (Startup Check) وبشكل دوري في الخلفية (Background Daemon):
  "هل مرت المدة المحددة (يومي / أسبوعي) على آخر نسخة تلقائية؟"
- إذا حان الموعد، ينفذ النسخة التلقائية فوراً.
- يطبق سياسة الاحتفاظ (Retention Policy): الإبقاء على آخر 7 نسخ تلقائية فقط وحذف الأقدم لتوفير المساحة.
"""

import json
import logging
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Any, Optional

from django.conf import settings

from .service import BackupService
from .storage import get_storage_provider

logger = logging.getLogger('training')

_scheduler_instance: Optional['AutoBackupScheduler'] = None
_scheduler_lock = threading.Lock()


class AutoBackupScheduler:
    """
    مدير الجدولة الذكية للنسخ الاحتياطي التلقائي
    """

    def __init__(self):
        self.storage = get_storage_provider()
        self.config_file = getattr(settings, 'BACKUP_STORAGE_DIR', settings.BASE_DIR / 'backups') / '.schedule_config.json'
        self.thread_started = False

    def get_config(self) -> Dict[str, Any]:
        """قراءة إعدادات الجدولة وحالة آخر نسخة وموعد النسخة القادمة"""
        default_config = {
            'is_enabled': getattr(settings, 'BACKUP_AUTO_ENABLED', True),
            'frequency': getattr(settings, 'BACKUP_AUTO_FREQUENCY', 'daily'),  # 'daily' or 'weekly'
            'retention_count': getattr(settings, 'BACKUP_RETENTION_COUNT', 7),
            'last_backup_time': None,
            'last_backup_file': None,
            'next_backup_time': None,
            'last_check_time': None,
        }

        if self.config_file.exists():
            try:
                with open(self.config_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    default_config.update(data)
            except Exception as e:
                logger.warning(f"تعذر قراءة ملف إعدادات الجدولة: {e}")

        # حساب الموعد القادم إذا لم يكن محسوباً
        if default_config.get('last_backup_time'):
            try:
                last_dt = datetime.fromisoformat(default_config['last_backup_time'])
                interval_hours = 24 if default_config['frequency'] == 'daily' else 168
                next_dt = last_dt + timedelta(hours=interval_hours)
                default_config['next_backup_time'] = next_dt.isoformat()
                default_config['next_backup_formatted'] = next_dt.strftime('%Y-%m-%d %H:%M')
            except Exception:
                pass

        return default_config

    def save_config(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        """تحديث وحفظ إعدادات الجدولة"""
        current = self.get_config()
        current.update(updates)
        try:
            self.config_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.config_file, 'w', encoding='utf-8') as f:
                json.dump(current, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"تعذر حفظ إعدادات الجدولة: {e}")
        return current

    def is_backup_due(self) -> bool:
        """فحص ما إذا كان موعد النسخة الاحتياطية التلقائية قد حان"""
        config = self.get_config()
        if not config.get('is_enabled', True):
            return False

        last_backup_str = config.get('last_backup_time')
        if not last_backup_str:
            # لم يتم أخذ أي نسخة تلقائية سابقة، إذن الموعد حان فوراً
            return True

        try:
            last_dt = datetime.fromisoformat(last_backup_str)
            frequency = config.get('frequency', 'daily')
            interval = timedelta(days=1) if frequency == 'daily' else timedelta(days=7)
            return datetime.now() >= (last_dt + interval)
        except Exception as e:
            logger.warning(f"خطأ في حساب موعد النسخة: {e}")
            return True

    def apply_retention_policy(self, keep_count: Optional[int] = None) -> int:
        """
        تطبيق سياسة الاحتفاظ: الإبقاء على آخر 7 نسخ تلقائية فقط وحذف النسخ التلقائية الأقدم
        """
        if keep_count is None:
            keep_count = self.get_config().get('retention_count', 7)

        all_backups = self.storage.list_backups()
        
        # تصفية النسخ التلقائية فقط (عدم المساس بالنسخ اليدوية نهائياً)
        auto_backups = [
            b for b in all_backups
            if b.get('backup_type') == 'automatic' or b['filename'].startswith('auto_backup_')
        ]

        deleted_count = 0
        if len(auto_backups) > keep_count:
            # النسخ مرتبة من الأحدث إلى الأقدم، نأخذ ما بعد الحد المسموح للحذف
            to_delete = auto_backups[keep_count:]
            for b in to_delete:
                fname = b['filename']
                logger.info(f"سياسة الاحتفاظ: جاري حذف النسخة التلقائية القديمة لتوفير المساحة: {fname}")
                if self.storage.delete(fname):
                    deleted_count += 1

        return deleted_count

    def check_and_run_if_due(self, force: bool = False) -> Dict[str, Any]:
        """
        فحص الاستحقاق وتنفيذ النسخ التلقائي فوراً إذا حان موعده،
        ثم تطبيق سياسة الاحتفاظ وتحديث حالة الجدولة.
        """
        config = self.get_config()
        is_enabled = config.get('is_enabled', True)

        if not is_enabled and not force:
            return {
                'ran': False,
                'reason': 'النسخ الاحتياطي التلقائي معطل حالياً في الإعدادات.',
            }

        due = self.is_backup_due()
        if not due and not force:
            return {
                'ran': False,
                'reason': f"لم يحن الموعد بعد. الموعد القادم: {config.get('next_backup_time')}",
            }

        logger.info("حان موعد النسخ الاحتياطي التلقائي الذكي. بدء التوليد...")
        try:
            service = BackupService(self.storage)
            backup_res = service.create_backup(
                backup_type='automatic',
                reason='نسخة احتياطية تلقائية مجدولة للنظام'
            )

            now = datetime.now()
            interval_hours = 24 if config.get('frequency', 'daily') == 'daily' else 168
            next_dt = now + timedelta(hours=interval_hours)

            # تطبيق سياسة الاحتفاظ
            deleted_old = self.apply_retention_policy(config.get('retention_count', 7))

            # تحديث ملف الحالة
            self.save_config({
                'last_backup_time': now.isoformat(),
                'last_backup_file': backup_res.get('filename'),
                'next_backup_time': next_dt.isoformat(),
                'last_check_time': now.isoformat(),
            })

            logger.info(
                f"اكتملت النسخة التلقائية بنجاح: {backup_res.get('filename')}. "
                f"تم حذف {deleted_old} نسخة قديمة وفق سياسة الاحتفاظ."
            )

            return {
                'ran': True,
                'backup_file': backup_res.get('filename'),
                'size_formatted': backup_res.get('size_formatted'),
                'deleted_old_count': deleted_old,
                'next_backup_time': next_dt.isoformat(),
            }
        except Exception as e:
            logger.error(f"فشل أثناء تنفيذ النسخ الاحتياطي التلقائي: {e}")
            return {
                'ran': False,
                'error': str(e),
            }

    def start_background_watcher(self, interval_seconds: int = 1800):
        """
        تشغيل خيط في الخلفية (Background Daemon Thread)
        يفحص كل نصف ساعة ما إذا كانت النسخة التلقائية مستحقة وينفذها في صمت.
        """
        with _scheduler_lock:
            if self.thread_started:
                return
            self.thread_started = True

        def _worker():
            # انتظار 10 ثوانٍ عند بدء التشغيل للتأكد من جاهزية السيرفر وقاعدة البيانات
            time.sleep(10)
            while True:
                try:
                    self.check_and_run_if_due()
                except Exception as ex:
                    logger.debug(f"استثناء في خيط النسخ التلقائي الخلفي: {ex}")
                time.sleep(interval_seconds)

        daemon_thread = threading.Thread(target=_worker, name="AutoBackupDaemon", daemon=True)
        daemon_thread.start()
        logger.info("تم تشغيل خيط المراقبة الخلفية للنسخ الاحتياطي التلقائي الذكي.")


def get_auto_backup_scheduler() -> AutoBackupScheduler:
    """الحصول على النسخة الفردية من مجدول النسخ التلقائي (Singleton)"""
    global _scheduler_instance
    if _scheduler_instance is None:
        with _scheduler_lock:
            if _scheduler_instance is None:
                _scheduler_instance = AutoBackupScheduler()
    return _scheduler_instance
