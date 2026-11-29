"""
منظومة النسخ الاحتياطي والاستعادة الشاملة (Database Backup & Restore System)
========================================================================
- تدعم فصل طبقة التخزين عبر نمط الاستراتيجية (Storage Strategy Pattern).
- توفر مزود تخزين محلي (LocalStorageProvider) ومزود سحابي جاهز للانتقال (CloudStorageProvider).
- تعتمد على محرك PostgreSQL (pg_dump / psql) مع ضغط .zip وضمان تكامل metadata.json.
- تتضمن آلية أمان إلزامية (Safety Backup & Rollback) قبل أي عملية استعادة.
- تدعم الجدولة الذكية التلقائية وسياسة الاحتفاظ (Retention Policy: آخر 7 نسخ).
- تدعم التصدير المخصص للجداول بصيغ CSV و JSON.
"""

from .storage import (
    BaseStorageProvider,
    LocalStorageProvider,
    CloudStorageProvider,
    get_storage_provider,
)
from .service import BackupService, BackupError, RestoreError
from .scheduler import AutoBackupScheduler, get_auto_backup_scheduler

__all__ = [
    'BaseStorageProvider',
    'LocalStorageProvider',
    'CloudStorageProvider',
    'get_storage_provider',
    'BackupService',
    'BackupError',
    'RestoreError',
    'AutoBackupScheduler',
    'get_auto_backup_scheduler',
]
