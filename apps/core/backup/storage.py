"""
طبقة تجريد التخزين (Storage Abstraction Layer)
==============================================
تطبيق نمط الاستراتيجية (Strategy Pattern) لفصل عملية إنشاء واستخراج النسخ
عن المكان الفعلي لحفظها وتخزينها، مما يتيح التبديل الفوري بين التخزين المحلي
والتخزين السحابي (Cloud Storage) دون الحاجة لتغيير المنطق الأساسي للنسخ.
"""

import abc
import json
import logging
import os
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any

from django.conf import settings

logger = logging.getLogger('training')


def format_bytes(size_bytes: int) -> str:
    """تحويل حجم الملف بالبايت إلى صيغة مقروءة وسهلة الفهم (KB, MB, GB)"""
    if size_bytes < 1024:
        return f"{size_bytes} بايت"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} كيلوبايت"
    elif size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.2f} ميجابايت"
    else:
        return f"{size_bytes / (1024 * 1024 * 1024):.2f} جيجابايت"


class BaseStorageProvider(abc.ABC):
    """
    الواجهة الأساسية المجردة لمزودات التخزين (Storage Strategy Interface).
    كافة مزودات التخزين (المحلية والسحابية) ترث من هذا الكلاس وتلتزم بعقده.
    """

    @abc.abstractmethod
    def save(self, source_path: Path, filename: str, metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """حفظ ملف نسخة احتياطية في وسيط التخزين"""
        pass

    @abc.abstractmethod
    def list_backups(self) -> List[Dict[str, Any]]:
        """جلب قائمة بكافة النسخ الاحتياطية المتوفرة مرتبة من الأحدث إلى الأقدم"""
        pass

    @abc.abstractmethod
    def get_file_path(self, filename: str) -> Path:
        """جلب مسار الملف المحلي أو مسار مؤقت جاهز للاستخدام"""
        pass

    @abc.abstractmethod
    def delete(self, filename: str) -> bool:
        """حذف ملف نسخة احتياطية من وسيط التخزين"""
        pass

    @abc.abstractmethod
    def get_metadata(self, filename: str) -> Optional[Dict[str, Any]]:
        """استخراج بيانات الميتا (metadata.json) الخاصة بالنسخة"""
        pass

    @abc.abstractmethod
    def get_stats(self) -> Dict[str, Any]:
        """إرجاع إحصائيات التخزين (المساحة المستخدمة، إجمالي النسخ، اسم المزود)"""
        pass


class LocalStorageProvider(BaseStorageProvider):
    """
    مزود التخزين المحلي (Local Storage Provider)
    يحفظ النسخ الاحتياطية داخل مجلد محلي آمن في المشروع (settings.BACKUP_STORAGE_DIR).
    """

    def __init__(self, base_dir: Optional[Path] = None):
        self.base_dir = Path(base_dir or getattr(settings, 'BACKUP_STORAGE_DIR', settings.BASE_DIR / 'backups'))
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _sanitize_filename(self, filename: str) -> str:
        """تنظيف اسم الملف لمنع أي محاولات لاختراق المسارات (Directory Traversal)"""
        clean_name = os.path.basename(filename).strip()
        if not clean_name or clean_name in ('.', '..') or '/' in clean_name or '\\' in clean_name:
            raise ValueError(f"اسم الملف غير صالح أمنياً: {filename}")
        return clean_name

    def save(self, source_path: Path, filename: str, metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        filename = self._sanitize_filename(filename)
        destination = self.base_dir / filename

        # نقل أو نسخ الملف لمجلد التخزين
        if Path(source_path).resolve() != destination.resolve():
            shutil.copy2(source_path, destination)

        size_bytes = destination.stat().st_size
        return {
            'filename': filename,
            'path': str(destination),
            'size_bytes': size_bytes,
            'size_formatted': format_bytes(size_bytes),
            'saved_at': datetime.now().isoformat(),
            'storage_provider': 'local',
        }

    def list_backups(self) -> List[Dict[str, Any]]:
        backups = []
        if not self.base_dir.exists():
            return backups

        for entry in self.base_dir.iterdir():
            if entry.is_file() and entry.suffix.lower() in ('.zip', '.sql'):
                try:
                    stat = entry.stat()
                    meta = self.get_metadata(entry.name) or {}
                    
                    # استخراج نوع النسخة من الميتا أو من بادئة اسم الملف
                    backup_type = meta.get('backup_type')
                    if not backup_type:
                        if 'auto' in entry.name.lower():
                            backup_type = 'automatic'
                        elif 'safety' in entry.name.lower():
                            backup_type = 'safety'
                        else:
                            backup_type = 'manual'

                    created_at_dt = datetime.fromtimestamp(stat.st_mtime)
                    created_at_str = meta.get('created_at_formatted') or created_at_dt.strftime('%Y-%m-%d %H:%M:%S')

                    backups.append({
                        'filename': entry.name,
                        'path': str(entry),
                        'size_bytes': stat.st_size,
                        'size_formatted': format_bytes(stat.st_size),
                        'created_at': created_at_str,
                        'timestamp': stat.st_mtime,
                        'backup_type': backup_type,
                        'schema_version': meta.get('schema_version', 'N/A'),
                        'total_tables': meta.get('total_tables', 0),
                        'database_name': meta.get('database_name', getattr(settings, 'DATABASES', {}).get('default', {}).get('NAME', 'academy_db')),
                        'created_by': meta.get('created_by', 'مدير النظام'),
                        'checksum_sha256': meta.get('checksum_sha256', ''),
                        'is_valid': True,
                    })
                except Exception as e:
                    logger.warning(f"تعذر قراءة ملف النسخة {entry.name}: {e}")

        # الترتيب من الأحدث إلى الأقدم
        backups.sort(key=lambda x: x.get('timestamp', 0), reverse=True)
        return backups

    def get_file_path(self, filename: str) -> Path:
        clean_name = self._sanitize_filename(filename)
        path = self.base_dir / clean_name
        if not path.exists():
            raise FileNotFoundError(f"ملف النسخة الاحتياطية غير موجود: {clean_name}")
        return path

    def delete(self, filename: str) -> bool:
        try:
            path = self.get_file_path(filename)
            if path.is_file():
                path.unlink()
                logger.info(f"تم حذف النسخة الاحتياطية المحلية: {filename}")
                return True
            return False
        except Exception as e:
            logger.error(f"فشل حذف النسخة الاحتياطية {filename}: {e}")
            return False

    def get_metadata(self, filename: str) -> Optional[Dict[str, Any]]:
        try:
            path = self.base_dir / self._sanitize_filename(filename)
            if not path.exists():
                return None

            # إذا كانت مضغوطة .zip نقرأ metadata.json مباشرة من داخلها دون فك كامل الملف
            if path.suffix.lower() == '.zip' and zipfile.is_zipfile(path):
                with zipfile.ZipFile(path, 'r') as zf:
                    if 'metadata.json' in zf.namelist():
                        with zf.open('metadata.json') as meta_file:
                            return json.loads(meta_file.read().decode('utf-8'))
            return None
        except Exception as e:
            logger.debug(f"لا توجد ميتا داتا أو تعذر قراءتها للملف {filename}: {e}")
            return None

    def get_stats(self) -> Dict[str, Any]:
        backups = self.list_backups()
        total_size = sum(b.get('size_bytes', 0) for b in backups)
        
        # حساب المساحة الحرة على القرص المحلي
        try:
            disk_usage = shutil.disk_usage(self.base_dir)
            free_space_bytes = disk_usage.free
            total_disk_bytes = disk_usage.total
        except Exception:
            free_space_bytes = 0
            total_disk_bytes = 0

        return {
            'provider': 'local',
            'provider_name_ar': 'التخزين المحلي (Local Storage)',
            'storage_directory': str(self.base_dir),
            'total_backups': len(backups),
            'total_size_bytes': total_size,
            'total_size_formatted': format_bytes(total_size),
            'free_disk_space_bytes': free_space_bytes,
            'free_disk_space_formatted': format_bytes(free_space_bytes),
            'is_cloud_ready': True,
        }


class CloudStorageProvider(BaseStorageProvider):
    """
    مزود التخزين السحابي (Cloud Storage Provider - S3 / GCS / R2 / MinIO)
    ======================================================================
    هيكل معماري جاهز ومجهز بالكامل للانتقال إلى السيرفرات السحابية عند النشر.
    يدعم بروتوكول Amazon S3 المتوافق مع (AWS S3, Google Cloud Storage,
    Cloudflare R2, DigitalOcean Spaces, MinIO).
    
    طريقة التفعيل مستقبلاً:
    1. تثبيت حزمة التخزين: pip install boto3
    2. ضبط المتغيرات في ملف .env:
       BACKUP_STORAGE_PROVIDER=cloud
       AWS_ACCESS_KEY_ID=your_access_key
       AWS_SECRET_ACCESS_KEY=your_secret_key
       AWS_STORAGE_BUCKET_NAME=academy-backups-bucket
       AWS_S3_REGION_NAME=eu-central-1
       AWS_S3_ENDPOINT_URL=https://... (اختياري لـ MinIO / R2)
    """

    def __init__(self):
        self.bucket_name = getattr(settings, 'AWS_STORAGE_BUCKET_NAME', os.getenv('AWS_STORAGE_BUCKET_NAME', ''))
        self.region_name = getattr(settings, 'AWS_S3_REGION_NAME', os.getenv('AWS_S3_REGION_NAME', 'us-east-1'))
        self.endpoint_url = getattr(settings, 'AWS_S3_ENDPOINT_URL', os.getenv('AWS_S3_ENDPOINT_URL', None))
        self.access_key = getattr(settings, 'AWS_ACCESS_KEY_ID', os.getenv('AWS_ACCESS_KEY_ID', ''))
        self.secret_key = getattr(settings, 'AWS_SECRET_ACCESS_KEY', os.getenv('AWS_SECRET_ACCESS_KEY', ''))
        self.prefix = getattr(settings, 'BACKUP_CLOUD_PREFIX', 'db_backups/')
        
        # مزود احتياطي محلي في حال تعذر الاتصال بالسحابة
        self._fallback_local = LocalStorageProvider()

    def _get_s3_client(self):
        """تهيئة عميل S3 عبر حزمة boto3 مع معالجة آمنة لعدم وجود الحزمة"""
        try:
            import boto3
            from botocore.config import Config
            return boto3.client(
                's3',
                aws_access_key_id=self.access_key,
                aws_secret_access_key=self.secret_key,
                region_name=self.region_name,
                endpoint_url=self.endpoint_url,
                config=Config(signature_version='s3v4', retries={'max_attempts': 3})
            )
        except ImportError:
            raise NotImplementedError(
                "حزمة 'boto3' غير مثبتة في البيئة الحالية. "
                "يرجى تشغيل `pip install boto3` لتفعيل مزود التخزين السحابي."
            )

    def save(self, source_path: Path, filename: str, metadata: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """رفع ملف النسخة الاحتياطية إلى سلة التخزين السحابية (S3 Bucket)"""
        s3 = self._get_s3_client()
        key = f"{self.prefix.rstrip('/')}/{filename}"
        
        # حفظ نسخة محلية احتياطية كإجراء حماية مضاعف
        local_res = self._fallback_local.save(source_path, filename, metadata)

        # رفع الملف للسحابة مع وسوم الميتا
        extra_args = {}
        if metadata:
            extra_args['Metadata'] = {
                'backup_type': str(metadata.get('backup_type', 'manual')),
                'created_at': str(metadata.get('created_at', '')),
                'schema_version': str(metadata.get('schema_version', '')),
            }

        s3.upload_file(str(source_path), self.bucket_name, key, ExtraArgs=extra_args)
        logger.info(f"تم رفع النسخة الاحتياطية بنجاح إلى السحابة: s3://{self.bucket_name}/{key}")

        return {
            'filename': filename,
            'cloud_key': key,
            'bucket': self.bucket_name,
            'size_bytes': local_res['size_bytes'],
            'size_formatted': local_res['size_formatted'],
            'saved_at': datetime.now().isoformat(),
            'storage_provider': 'cloud',
        }

    def list_backups(self) -> List[Dict[str, Any]]:
        """استرجاع قائمة النسخ الاحتياطية من السلة السحابية"""
        try:
            s3 = self._get_s3_client()
            response = s3.list_objects_v2(Bucket=self.bucket_name, Prefix=self.prefix)
            backups = []
            
            for obj in response.get('Contents', []):
                key = obj['Key']
                filename = os.path.basename(key)
                if not filename or not filename.endswith(('.zip', '.sql')):
                    continue
                
                size_bytes = obj['Size']
                last_modified = obj['LastModified']
                
                backups.append({
                    'filename': filename,
                    'cloud_key': key,
                    'size_bytes': size_bytes,
                    'size_formatted': format_bytes(size_bytes),
                    'created_at': last_modified.strftime('%Y-%m-%d %H:%M:%S'),
                    'timestamp': last_modified.timestamp(),
                    'backup_type': 'automatic' if 'auto' in filename.lower() else ('safety' if 'safety' in filename.lower() else 'manual'),
                    'is_valid': True,
                    'storage_provider': 'cloud',
                })
            
            backups.sort(key=lambda x: x.get('timestamp', 0), reverse=True)
            return backups
        except Exception as e:
            logger.warning(f"تعذر الاتصال بالسحابة لجلب النسخ، الرجوع للمزود المحلي: {e}")
            return self._fallback_local.list_backups()

    def get_file_path(self, filename: str) -> Path:
        """تنزيل النسخة من السحابة إلى ملف مؤقت محلي إذا لزم الأمر للاستعادة"""
        try:
            # إذا كانت موجودة محلياً يتم تقديمها فوراً
            local_path = self._fallback_local.get_file_path(filename)
            if local_path.exists():
                return local_path
        except FileNotFoundError:
            pass

        s3 = self._get_s3_client()
        key = f"{self.prefix.rstrip('/')}/{filename}"
        download_dest = self._fallback_local.base_dir / filename
        s3.download_file(self.bucket_name, key, str(download_dest))
        return download_dest

    def delete(self, filename: str) -> bool:
        """حذف النسخة من السحابة والمحلي"""
        try:
            s3 = self._get_s3_client()
            key = f"{self.prefix.rstrip('/')}/{filename}"
            s3.delete_object(Bucket=self.bucket_name, Key=key)
            self._fallback_local.delete(filename)
            return True
        except Exception as e:
            logger.error(f"فشل حذف النسخة السحابية {filename}: {e}")
            return False

    def get_metadata(self, filename: str) -> Optional[Dict[str, Any]]:
        return self._fallback_local.get_metadata(filename)

    def get_stats(self) -> Dict[str, Any]:
        backups = self.list_backups()
        total_size = sum(b.get('size_bytes', 0) for b in backups)
        return {
            'provider': 'cloud',
            'provider_name_ar': f"التخزين السحابي (S3 Bucket: {self.bucket_name or 'Not configured'})",
            'bucket_name': self.bucket_name,
            'region': self.region_name,
            'total_backups': len(backups),
            'total_size_bytes': total_size,
            'total_size_formatted': format_bytes(total_size),
            'is_cloud_ready': True,
        }


def get_storage_provider(provider_type: Optional[str] = None) -> BaseStorageProvider:
    """
    مصنع نمط الاستراتيجية (Factory Function):
    يُرجع مزود التخزين النشط وفقاً للإعدادات (افتراضياً: LocalStorageProvider)
    """
    provider_name = (provider_type or getattr(settings, 'BACKUP_STORAGE_PROVIDER', 'local')).lower()
    
    if provider_name == 'cloud':
        return CloudStorageProvider()
    return LocalStorageProvider()
