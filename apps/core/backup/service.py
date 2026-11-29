"""
محرك عمليات النسخ الاحتياطي والاستعادة والتصدير (PostgreSQL Backup & Restore Service)
====================================================================================
- تنفيذ النسخ الكامل لقاعدة بيانات PostgreSQL عبر أداة pg_dump وضغطها بصيغة .zip مع metadata.json.
- استعادة البيانات بدقة متناهية عبر أداة psql.
- إجبار النظام على إنشاء "نسخة أمان مؤقتة" تلقائياً قبل الاستعادة مع التراجع الآلي (Rollback).
- تصدير بيانات الجداول المخصصة بصيغ CSV (مع UTF-8 BOM للتوافق التام مع Excel) و JSON.
"""

import codecs
import csv
import hashlib
import json
import logging
import os
import shutil
import subprocess
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, connections
from django.http import HttpResponse

from .storage import get_storage_provider, format_bytes

logger = logging.getLogger('training')


class BackupError(Exception):
    """خطأ أثناء إنشاء النسخة الاحتياطية"""
    pass


class RestoreError(Exception):
    """خطأ أثناء عملية استعادة النسخة الاحتياطية"""
    pass


class BackupService:
    """
    الخدمة المركزية لإدارة عمليات النسخ والاستعادة والتصدير لقاعدة البيانات
    """

    def __init__(self, storage_provider=None):
        self.storage = storage_provider or get_storage_provider()
        self.db_config = settings.DATABASES.get('default', {})
        self.db_engine = self.db_config.get('ENGINE', '')
        self.db_name = self.db_config.get('NAME', 'academy_db')
        self.db_user = self.db_config.get('USER', 'postgres')
        self.db_password = self.db_config.get('PASSWORD', '')
        self.db_host = self.db_config.get('HOST', 'localhost') or 'localhost'
        self.db_port = str(self.db_config.get('PORT', '5432') or '5432')

    def find_pg_tool(self, tool_name: str) -> str:
        """
        البحث الذكي عن أدوات PostgreSQL (pg_dump / psql) عبر المسارات المحددة،
        المتغيرات البيئية، أو المسارات الشائعة في Windows و Linux.
        """
        # 1. فحص الإعدادات والمتغيرات البيئية المباشرة
        custom_bin_dir = getattr(settings, 'PG_BIN_DIR', '') or os.getenv('PG_BIN_DIR', '')
        if custom_bin_dir:
            exe_ext = '.exe' if os.name == 'nt' else ''
            candidate = Path(custom_bin_dir) / f"{tool_name}{exe_ext}"
            if candidate.exists():
                return str(candidate)

        # 2. فحص متغير المسار العام PATH
        path_in_env = shutil.which(tool_name)
        if path_in_env:
            return path_in_env

        # 3. فحص المسارات الشائعة في أنظمة Windows
        if os.name == 'nt':
            for ver in [17, 18, 16, 15, 14, 13, 12]:
                common_paths = [
                    Path(f"C:/Program Files/PostgreSQL/{ver}/bin/{tool_name}.exe"),
                    Path(f"C:/Program Files (x86)/PostgreSQL/{ver}/bin/{tool_name}.exe"),
                ]
                for p in common_paths:
                    if p.exists():
                        return str(p)

        # 4. فحص المسارات الشائعة في أنظمة Linux / Unix / Docker
        common_linux_paths = [
            f"/usr/lib/postgresql/17/bin/{tool_name}",
            f"/usr/lib/postgresql/16/bin/{tool_name}",
            f"/usr/lib/postgresql/15/bin/{tool_name}",
            f"/usr/bin/{tool_name}",
            f"/usr/local/bin/{tool_name}",
        ]
        for p in common_linux_paths:
            if Path(p).exists():
                return p

        raise FileNotFoundError(
            f"تعذر العثور على أداة PostgreSQL '{tool_name}'. "
            f"يرجى التأكد من تثبيت PostgreSQL أو ضبط مسار PG_BIN_DIR في ملف .env"
        )

    def _get_pg_env(self) -> Dict[str, str]:
        """إعداد بيئة تشغيل آمنة لأدوات PostgreSQL تتضمن كلمة المرور دون تمريرها كمعامل مكشوف"""
        env = os.environ.copy()
        if self.db_password:
            env['PGPASSWORD'] = str(self.db_password)
        return env

    def _get_database_metadata(self) -> Dict[str, Any]:
        """استخراج بيانات المخطط والجداول وإصدار الهجرة الحالية"""
        schema_version = 'initial'
        tables_list = []
        pg_version = 'PostgreSQL'

        try:
            # استخراج آخر هجرة مطبقة
            from django.db.migrations.recorder import MigrationRecorder
            recorder = MigrationRecorder(connection)
            latest_migration = recorder.migration_qs.order_by('-applied', '-id').first()
            if latest_migration:
                schema_version = f"{latest_migration.app}.{latest_migration.name}"
        except Exception as e:
            logger.debug(f"تعذر استخراج إصدار الهجرة: {e}")

        try:
            # جلب قائمة الجداول
            tables_list = connection.introspection.table_names()
        except Exception as e:
            logger.debug(f"تعذر استخراج قائمة الجداول: {e}")

        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT version();")
                row = cursor.fetchone()
                if row:
                    pg_version = row[0].split(',')[0]
        except Exception as e:
            logger.debug(f"تعذر استخراج إصدار الخادم: {e}")

        return {
            'schema_version': schema_version,
            'total_tables': len(tables_list),
            'tables_list': tables_list,
            'pg_version': pg_version,
        }

    def _calculate_sha256(self, file_path: Path) -> str:
        """حساب البصمة الرقمية SHA-256 للملف لضمان تكامله ومطابقته"""
        sha256 = hashlib.sha256()
        with open(file_path, 'rb') as f:
            for chunk in iter(lambda: f.read(65536), b''):
                sha256.update(chunk)
        return sha256.hexdigest()

    def create_backup(
        self,
        backup_type: str = 'manual',
        user: Optional[Any] = None,
        reason: str = ''
    ) -> Dict[str, Any]:
        """
        إنشاء نسخة احتياطية كاملة لقاعدة بيانات PostgreSQL:
        1. تشغيل pg_dump لتوليد ملف SQL نظيف وشامل.
        2. إنشاء ملف metadata.json يحتوي تفاصيل النسخة ومخططها.
        3. ضغط الملفين في أرشيف .zip مضغوط ومحمي.
        4. حفظ الأرشيف عبر Storage Provider وتسجيل النشاط.
        """
        pg_dump_bin = self.find_pg_tool('pg_dump')
        now = datetime.now()
        timestamp_str = now.strftime('%Y%m%d_%H%M%S')
        
        # اختيار بادئة اسم الملف بحسب النوع
        prefix_map = {
            'manual': 'backup_manual',
            'automatic': 'auto_backup',
            'safety': 'safety_backup_before_restore',
        }
        prefix = prefix_map.get(backup_type, 'backup')
        archive_name = f"{prefix}_{timestamp_str}.zip"

        username = 'نظام تلقائي'
        if user and hasattr(user, 'username'):
            username = user.get_full_name() or user.username

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_dir_path = Path(temp_dir)
            sql_file_path = temp_dir_path / "database.sql"
            meta_file_path = temp_dir_path / "metadata.json"
            zip_file_path = temp_dir_path / archive_name

            # أوامر pg_dump لضمان تصدير كامل، مستقل، ونظيف
            cmd = [
                pg_dump_bin,
                "-h", self.db_host,
                "-p", self.db_port,
                "-U", self.db_user,
                "-d", self.db_name,
                "--clean",
                "--if-exists",
                "--no-owner",
                "--no-privileges",
                "--encoding=UTF8",
                "-f", str(sql_file_path),
            ]

            logger.info(f"بدء توليد النسخة الاحتياطية ({backup_type}) عبر pg_dump...")
            result = subprocess.run(
                cmd,
                env=self._get_pg_env(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False
            )

            if result.returncode != 0:
                err_msg = result.stderr.strip() or "فشل غير معروف في أداة pg_dump"
                logger.error(f"فشل pg_dump: {err_msg}")
                raise BackupError(f"تعذر إنشاء النسخة الاحتياطية: {err_msg}")

            if not sql_file_path.exists() or sql_file_path.stat().st_size == 0:
                raise BackupError("أنتجت أداة pg_dump ملفاً فارغاً أو غير صالح.")

            sql_size = sql_file_path.stat().st_size
            sql_checksum = self._calculate_sha256(sql_file_path)
            db_meta = self._get_database_metadata()

            # إعداد بيانات الميتا الوصفية الكاملة
            metadata = {
                'filename': archive_name,
                'backup_type': backup_type,
                'created_at': now.isoformat(),
                'created_at_formatted': now.strftime('%Y-%m-%d %H:%M:%S'),
                'created_by': username,
                'reason': reason or ('نسخة يدوية بناء على طلب الأدمن' if backup_type == 'manual' else 'نسخة تلقائية مجدولة'),
                'database_name': self.db_name,
                'database_host': self.db_host,
                'postgres_version': db_meta['pg_version'],
                'schema_version': db_meta['schema_version'],
                'total_tables': db_meta['total_tables'],
                'tables_list': db_meta['tables_list'],
                'sql_size_bytes': sql_size,
                'sql_size_formatted': format_bytes(sql_size),
                'checksum_sha256': sql_checksum,
                'app_name': 'نظام تسجيل واستخراج النتائج والشهادات',
                'format_version': '1.0',
            }

            with open(meta_file_path, 'w', encoding='utf-8') as f:
                json.dump(metadata, f, ensure_ascii=False, indent=2)

            # ضغط الملفات داخل أرشيف ZIP
            with zipfile.ZipFile(zip_file_path, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
                zf.write(sql_file_path, arcname="database.sql")
                zf.write(meta_file_path, arcname="metadata.json")

            # حفظ الأرشيف في وسيط التخزين النشط
            save_result = self.storage.save(zip_file_path, archive_name, metadata)

            # تسجيل العملية في سجل النشاط والعمليات
            try:
                from apps.core.models import ActivityLog, ActivityAction, ActivityCategory
                ActivityLog.objects.create(
                    action_type=ActivityAction.CREATE,
                    action_category=ActivityCategory.SYSTEM,
                    username=username,
                    description=f"إنشاء نسخة احتياطية [{backup_type}]: {archive_name} ({save_result.get('size_formatted')})",
                    ip_address='127.0.0.1',
                )
            except Exception as e:
                logger.warning(f"تعذر تسجيل العملية في ActivityLog: {e}")

            logger.info(f"تم إنشاء وحفظ النسخة الاحتياطية بنجاح: {archive_name}")
            return {
                **save_result,
                'metadata': metadata,
            }

    def restore_backup(
        self,
        filename: Optional[str] = None,
        uploaded_file: Optional[Any] = None,
        user: Optional[Any] = None,
        is_rollback: bool = False
    ) -> Dict[str, Any]:
        """
        استعادة قاعدة البيانات مع نظام الأمان والتراجع الإلزامي:
        1. التحقق من صلاحية الملف واستخراج الـ SQL.
        2. أخذ "نسخة أمان مؤقتة" تلقائياً قبل لمس أو استبدال قاعدة البيانات.
        3. تشغيل أداة psql لتطبيق النسخة.
        4. في حال حدوث أي خطأ: التراجع الفوري (Rollback) واسترجاع نسخة الأمان.
        """
        psql_bin = self.find_pg_tool('psql')
        username = 'نظام تلقائي'
        if user and hasattr(user, 'username'):
            username = user.get_full_name() or user.username

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_dir_path = Path(temp_dir)
            target_sql_path: Optional[Path] = None
            metadata = {}

            # أ) تحديد مصدر الملف وفحصه
            if uploaded_file:
                upload_name = os.path.basename(uploaded_file.name)
                saved_upload_path = temp_dir_path / upload_name
                with open(saved_upload_path, 'wb') as dest:
                    for chunk in uploaded_file.chunks():
                        dest.write(chunk)

                if upload_name.lower().endswith('.zip') and zipfile.is_zipfile(saved_upload_path):
                    with zipfile.ZipFile(saved_upload_path, 'r') as zf:
                        zf.extractall(temp_dir_path)
                        # البحث عن ملف SQL في المحتويات
                        for item in zf.namelist():
                            if item.lower().endswith('.sql'):
                                target_sql_path = temp_dir_path / item
                                break
                        if 'metadata.json' in zf.namelist():
                            try:
                                with open(temp_dir_path / 'metadata.json', 'r', encoding='utf-8') as mf:
                                    metadata = json.load(mf)
                            except Exception:
                                pass
                elif upload_name.lower().endswith('.sql'):
                    target_sql_path = saved_upload_path
                else:
                    raise RestoreError("الملف المرفوع غير مدعوم. الصيغ المقبولة هي (.zip أو .sql).")
                target_filename = upload_name
            elif filename:
                target_filename = os.path.basename(filename)
                archive_path = self.storage.get_file_path(target_filename)
                
                if archive_path.suffix.lower() == '.zip' and zipfile.is_zipfile(archive_path):
                    with zipfile.ZipFile(archive_path, 'r') as zf:
                        zf.extractall(temp_dir_path)
                        for item in zf.namelist():
                            if item.lower().endswith('.sql'):
                                target_sql_path = temp_dir_path / item
                                break
                        if 'metadata.json' in zf.namelist():
                            try:
                                with open(temp_dir_path / 'metadata.json', 'r', encoding='utf-8') as mf:
                                    metadata = json.load(mf)
                            except Exception:
                                pass
                elif archive_path.suffix.lower() == '.sql':
                    target_sql_path = archive_path
                else:
                    raise RestoreError(f"صيغة الملف {target_filename} غير صالحة للاستعادة.")
            else:
                raise RestoreError("لم يتم تحديد اسم ملف أو رفع ملف للاستعادة.")

            if not target_sql_path or not target_sql_path.exists():
                raise RestoreError("لم يتم العثور على ملف SQL صالح داخل الأرشيف المحدد.")

            # ب) إنشاء نسخة أمان مؤقتة قبل التعديل (Safety Backup) ما لم تكن العملية تراجعاً
            safety_backup_name = None
            if not is_rollback:
                logger.info("جاري إنشاء نسخة أمان مؤقتة إلزامية قبل بدء الاستعادة...")
                try:
                    safety_res = self.create_backup(
                        backup_type='safety',
                        user=user,
                        reason=f"نسخة أمان مؤقتة تلقائية قبل استعادة {target_filename}"
                    )
                    safety_backup_name = safety_res.get('filename')
                    logger.info(f"تم أخذ نسخة الأمان المؤقتة بنجاح: {safety_backup_name}")
                except Exception as e:
                    logger.error(f"فشل أخذ نسخة الأمان المؤقتة: {e}")
                    raise RestoreError(
                        f"تم إلغاء عملية الاستعادة حماية لبياناتك: فشل أخذ نسخة الأمان المؤقتة ({e})."
                    )

            # ج) إغلاق كافة اتصالات Django الحالية بقاعدة البيانات لتفادي التعليق (Locking)
            try:
                connections.close_all()
            except Exception as e:
                logger.debug(f"إغلاق الاتصالات: {e}")

            # د) تنفيذ الاستعادة عبر أداة psql
            cmd = [
                psql_bin,
                "-h", self.db_host,
                "-p", self.db_port,
                "-U", self.db_user,
                "-d", self.db_name,
                "-v", "ON_ERROR_STOP=1",
                "-f", str(target_sql_path),
            ]

            logger.info(f"تنفيذ psql لاستعادة {target_filename}...")
            result = subprocess.run(
                cmd,
                env=self._get_pg_env(),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=False
            )

            # هـ) فحص نتيجة الاستعادة والتعامل مع حالات الفشل والتراجع (Rollback)
            if result.returncode != 0:
                raw_err = result.stderr.strip() or "فشل غير معروف في أداة psql أثناء تنفيذ الاستعادة."
                logger.error(f"فشلت الاستعادة عبر psql: {raw_err}")

                # التراجع الفوري إذا كانت هناك نسخة أمان ولم نكن في حالة تراجع
                if not is_rollback and safety_backup_name:
                    logger.critical(f"بدء التراجع الآلي (Rollback) واستعادة نسخة الأمان: {safety_backup_name}...")
                    try:
                        self.restore_backup(
                            filename=safety_backup_name,
                            user=user,
                            is_rollback=True
                        )
                        rollback_msg = "تم التراجع الآلي واستعادة نسخة الأمان بنجاح دون أي فقدان للبيانات."
                    except Exception as rollback_err:
                        rollback_msg = f"تحذير حرج: فشل التراجع التلقائي أيضاً: {rollback_err}"
                        logger.critical(rollback_msg)

                    raise RestoreError(
                        f"فشلت عملية الاستعادة: {raw_err}. {rollback_msg}"
                    )
                else:
                    raise RestoreError(f"فشلت عملية الاستعادة: {raw_err}")

            # و) التأكد من عودة الاتصال بقاعدة البيانات بشكل سليم
            try:
                connection.ensure_connection()
            except Exception as e:
                logger.warning(f"إعادة تأكيد الاتصال بعد الاستعادة: {e}")

            # تسجيل نجاح الاستعادة في ActivityLog
            try:
                from apps.core.models import ActivityLog, ActivityAction, ActivityCategory
                ActivityLog.objects.create(
                    action_type=ActivityAction.UPDATE,
                    action_category=ActivityCategory.SYSTEM,
                    username=username,
                    description=f"استعادة قاعدة البيانات بنجاح من النسخة: {target_filename}",
                    ip_address='127.0.0.1',
                )
            except Exception as e:
                logger.warning(f"تعذر تسجيل الاستعادة في ActivityLog: {e}")

            return {
                'success': True,
                'filename': target_filename,
                'safety_backup': safety_backup_name,
                'restored_at': datetime.now().isoformat(),
                'metadata': metadata,
            }

    def delete_backup(self, filename: str, user: Optional[Any] = None) -> bool:
        """حذف ملف نسخة احتياطية من التخزين مع تسجيل العملية"""
        username = 'مدير النظام'
        if user and hasattr(user, 'username'):
            username = user.get_full_name() or user.username

        success = self.storage.delete(filename)
        if success:
            try:
                from apps.core.models import ActivityLog, ActivityAction, ActivityCategory
                ActivityLog.objects.create(
                    action_type=ActivityAction.DELETE,
                    action_category=ActivityCategory.SYSTEM,
                    username=username,
                    description=f"حذف النسخة الاحتياطية: {filename}",
                    ip_address='127.0.0.1',
                )
            except Exception as e:
                logger.warning(f"تعذر تسجيل الحذف في ActivityLog: {e}")
        return success

    def get_available_tables_for_export(self) -> List[Dict[str, Any]]:
        """
        جلب قائمة الجداول الرئيسية في قاعدة البيانات مع مسمياتها العربية الصديقة وعدد صفوفها
        """
        arabic_table_labels = {
            'training_trainee': 'سجل وبيانات الدارسين',
            'training_traineerelative': 'أقارب وأولياء أمور الدارسين',
            'training_course': 'الدورات والمناهج التدريبية',
            'training_coursecategory': 'تصنيفات ومجالات الدورات',
            'training_coursesession': 'انعقادات الدورات والدفعات',
            'training_courseenrollment': 'تسجيل الدارسين بالدورات والدرجات النهائية',
            'training_instructor': 'هيئة التعليم والمعلمون',
            'training_subject': 'المواد الدراسية والمناهج',
            'training_traineesubjectgrade': 'درجات المواد والامتحانات التفصيلية',
            'training_disciplineinfraction': 'مخالفات الضبط والربط والجزاءات',
            'training_activitylog': 'سجل النشاط والعمليات ومسار التدقيق',
            'training_institute': 'المعاهد والمنشآت التدريبية',
            'training_certificatesettings': 'إعدادات وقوالب الشهادات',
            'training_movementordersettings': 'إعدادات وقوالب أوامر التحرك',
            'training_systemsettings': 'إعدادات وهوية وألوان النظام',
            'auth_user': 'حسابات المستخدمين ومديري النظام',
            'training_userprofile': 'الملفات الشخصية وصلاحيات المستخدمين',
            'placement_exams_placementexamorder': 'أوامر امتحانات تحديد المستوى',
            'placement_exams_placementexamcandidate': 'ممتحنو ومرشحو تحديد المستوى',
        }

        try:
            db_tables = connection.introspection.table_names()
        except Exception:
            db_tables = list(arabic_table_labels.keys())

        tables_data = []
        for table_name in db_tables:
            # تجاهل جداول النظام الداخلية الخاصة بـ Django التي لا تهم الأدمن
            if table_name.startswith(('django_', 'auth_group', 'auth_permission')):
                continue

            label = arabic_table_labels.get(table_name, table_name)
            row_count = 0
            try:
                with connection.cursor() as cursor:
                    cursor.execute(f'SELECT COUNT(*) FROM "{table_name}";')
                    row_count = cursor.fetchone()[0]
            except Exception:
                row_count = 0

            tables_data.append({
                'table_name': table_name,
                'label_ar': label,
                'row_count': row_count,
            })

        # ترتيب الجداول بالأهمية (الجداول المخصصة بالاسم العربي أولاً)
        tables_data.sort(key=lambda t: (0 if t['table_name'] in arabic_table_labels else 1, t['label_ar']))
        return tables_data

    def export_table(self, table_name: str, export_format: str = 'csv') -> HttpResponse:
        """
        تصدير بيانات جدول محدد يختاره الأدمن:
        - صيغة CSV: تتضمن UTF-8 BOM لضمان فتح النصوص العربية في Excel بدون أي تشويه.
        - صيغة JSON: ملف JSON منسق يدعم الترميز العربي الكامل.
        """
        available_tables = connection.introspection.table_names()
        if table_name not in available_tables:
            raise ValueError(f"الجدول المطلوب '{table_name}' غير موجود في قاعدة البيانات.")

        now_str = datetime.now().strftime('%Y%m%d_%H%M%S')
        clean_table_name = table_name.replace('training_', '').replace('apps_', '')

        with connection.cursor() as cursor:
            cursor.execute(f'SELECT * FROM "{table_name}";')
            columns = [col[0] for col in cursor.description]
            rows = cursor.fetchall()

        if export_format.lower() == 'json':
            records = []
            for row in rows:
                record = {}
                for col_name, val in zip(columns, row):
                    if isinstance(val, (datetime, Path)):
                        val = str(val)
                    elif hasattr(val, 'isoformat'):
                        val = val.isoformat()
                    record[col_name] = val
                records.append(record)

            json_content = json.dumps(records, ensure_ascii=False, indent=2, cls=DjangoJSONEncoder)
            response = HttpResponse(json_content, content_type='application/json; charset=utf-8')
            response['Content-Disposition'] = f'attachment; filename="export_{clean_table_name}_{now_str}.json"'
            return response

        # التصدير بصيغة CSV مع BOM
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="export_{clean_table_name}_{now_str}.csv"'
        
        # كتابة علامة ترتيب البايتات (UTF-8 BOM: \xef\xbb\xbf) لفتح الملف في Microsoft Excel فوراً
        response.write(codecs.BOM_UTF8)
        
        writer = csv.writer(response)
        writer.writerow(columns)
        for row in rows:
            formatted_row = []
            for cell in row:
                if cell is None:
                    formatted_row.append('')
                elif isinstance(cell, (datetime, Path)):
                    formatted_row.append(str(cell))
                elif isinstance(cell, bool):
                    formatted_row.append('نعم' if cell else 'لا')
                else:
                    formatted_row.append(str(cell))
            writer.writerow(formatted_row)

        return response
