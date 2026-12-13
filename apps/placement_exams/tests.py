"""
اختبارات شاملة لخدمات وقواعد عمل امتحانات تحديد المستوى.
تغطي:
1. الترقيم السنوي وتوليد الأكواد المستقلة لكل معهد وسنة.
2. إعادة استخدام الرقم المحذوف قبل تأكيد الانعقاد.
3. منع حذف الطلبات المؤكدة أو المعتمدة.
4. حساب الأشهر التقويمية الستة وحالات الأهلية والذكرى السادسة بدقة.
5. البحث عن النتائج المؤهلة والفرز للأحدث.
6. الاحتساب النسبي للدرجات المنقولة وعدم المساس بالسجل السابق إطلاقاً.
7. استبدال النتيجة المنقولة عند إعادة الدارس للامتحان.
"""

from datetime import date
from decimal import Decimal
from django.test import TestCase
from django.core.exceptions import ValidationError
from django.contrib.auth.models import User

from apps.core.models import Institute
from apps.trainees.models import Trainee, TraineeCategory
from apps.academic.models import Instructor, InstructorCategory

from .models import (
    PlacementExamOrder,
    PlacementExamCandidate,
    PlacementExamStatus,
    AttendanceStatus,
    CandidateActionType,
    AssessmentType,
)
from .services import (
    get_next_order_number,
    delete_placement_order,
    is_eligible_calendar_months,
    get_six_month_anniversary,
    find_eligible_previous_result,
    calculate_transferred_scores,
    apply_transfer_to_candidate,
    replace_transferred_with_new_exam,
)


class PlacementExamServicesTestCase(TestCase):
    def setUp(self):
        # تجهيز المعاهد
        self.institute1 = Institute.objects.create(
            code='inst-armored',
            name='معهد المدرعات',
            parent_unit='قيادة سلاح المدرعات'
        )
        self.institute2 = Institute.objects.create(
            code='inst-infantry',
            name='معهد المشاة',
            parent_unit='قيادة سلاح المشاة'
        )

        # مستخدم للنظام
        self.user = User.objects.create_user(username='officer1', password='password123')

        # معلم مشرف
        self.instructor = Instructor.objects.create(
            institute=self.institute1,
            military_number='112233',
            name='قاسم ابوه',
            rank='مقدم',
            category=InstructorCategory.OFFICER,
            force='القوات البرية',
            unit='سلاح المدرعات'
        )

        # دارس للاختبار
        self.trainee = Trainee.objects.create(
            institute=self.institute1,
            military_number='482910',
            name='عثمان البشير فضل المولى',
            category=TraineeCategory.OFFICER,
            force='القوات البرية السودانية',
            unit='سلاح المدرعات (الشجرة)'
        )

    # -----------------------------------------------------------------
    # 1. اختبارات الترقيم السنوي
    # -----------------------------------------------------------------
    def test_get_next_order_number_basic(self):
        """يبدأ الترقيم من 1 ويولد كود بصيغة 001/2026"""
        num, code = get_next_order_number(self.institute1, year=2026)
        self.assertEqual(num, 1)
        self.assertEqual(code, '001/2026')

    def test_order_number_independent_per_institute_and_year(self):
        """الترقيم مستقل تماماً لكل معهد ولكل سنة ميلادية"""
        # معهد 1 سنة 2026
        PlacementExamOrder.objects.create(
            institute=self.institute1,
            year=2026,
            internal_order_number=1,
            signal_number='SIG-01',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 1, 10),
            exam_date=date(2026, 1, 20)
        )
        num1_2026, code1_2026 = get_next_order_number(self.institute1, year=2026)
        self.assertEqual(num1_2026, 2)
        self.assertEqual(code1_2026, '002/2026')

        # نفس المعهد سنة 2027 يبدأ من 1
        num1_2027, code1_2027 = get_next_order_number(self.institute1, year=2027)
        self.assertEqual(num1_2027, 1)
        self.assertEqual(code1_2027, '001/2027')

        # معهد 2 سنة 2026 يبدأ أيضاً من 1
        num2_2026, code2_2026 = get_next_order_number(self.institute2, year=2026)
        self.assertEqual(num2_2026, 1)
        self.assertEqual(code2_2026, '001/2026')

    def test_reuse_deleted_order_number_before_confirmation(self):
        """إعادة استخدام رقم الطلب المحذوف قبل تأكيد الانعقاد"""
        order1 = PlacementExamOrder.objects.create(
            institute=self.institute1,
            year=2026,
            internal_order_number=1,
            signal_number='SIG-01',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 1, 10),
            exam_date=date(2026, 1, 20),
            status=PlacementExamStatus.IN_PROGRESS
        )
        order2 = PlacementExamOrder.objects.create(
            institute=self.institute1,
            year=2026,
            internal_order_number=2,
            signal_number='SIG-02',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 1, 12),
            exam_date=date(2026, 1, 22),
            status=PlacementExamStatus.IN_PROGRESS
        )
        order3 = PlacementExamOrder.objects.create(
            institute=self.institute1,
            year=2026,
            internal_order_number=3,
            signal_number='SIG-03',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 1, 14),
            exam_date=date(2026, 1, 24),
            status=PlacementExamStatus.IN_PROGRESS
        )

        # حذف الطلب رقم 2
        delete_placement_order(order2)

        # توليد الرقم التالي يجب أن يسترجع 2 كأصغر فجوة متاحة
        next_num, next_code = get_next_order_number(self.institute1, year=2026)
        self.assertEqual(next_num, 2)
        self.assertEqual(next_code, '002/2026')

    def test_prevent_delete_confirmed_or_approved_order(self):
        """منع حذف الطلب بمجرد تأكيد انعقاده أو اعتماده"""
        confirmed_order = PlacementExamOrder.objects.create(
            institute=self.institute1,
            year=2026,
            internal_order_number=1,
            signal_number='SIG-01',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 1, 10),
            exam_date=date(2026, 1, 20),
            status=PlacementExamStatus.CONFIRMED,
            is_confirmed=True
        )
        with self.assertRaises(ValidationError):
            delete_placement_order(confirmed_order)

        approved_order = PlacementExamOrder.objects.create(
            institute=self.institute1,
            year=2026,
            internal_order_number=2,
            signal_number='SIG-02',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 1, 10),
            exam_date=date(2026, 1, 20),
            status=PlacementExamStatus.APPROVED,
            is_confirmed=True
        )
        with self.assertRaises(ValidationError):
            delete_placement_order(approved_order)

    # -----------------------------------------------------------------
    # 2. اختبارات حساب الأشهر التقويمية
    # -----------------------------------------------------------------
    def test_six_calendar_months_anniversary_cases(self):
        """فحص دقيق لحساب الذكرى السادسة بدقة الأشهر التقويمية وليس 180 يوماً"""
        # حالة 1: امتحان 10 مايو 2026 -> الذكرى السادسة 10 نوفمبر 2026
        prev_date = date(2026, 5, 10)
        self.assertEqual(get_six_month_anniversary(prev_date), date(2026, 11, 10))

        # 9 نوفمبر مؤهل (< 6 أشهر)
        self.assertTrue(is_eligible_calendar_months(prev_date, date(2026, 11, 9)))
        # 10 نوفمبر (يوم الذكرى نفسه) غير مؤهل
        self.assertFalse(is_eligible_calendar_months(prev_date, date(2026, 11, 10)))
        # 11 نوفمبر غير مؤهل
        self.assertFalse(is_eligible_calendar_months(prev_date, date(2026, 11, 11)))

        # حالة 2: نهاية الشهر والسنوات الكبيسة (31 أغسطس 2023 -> 29 فبراير 2024 سنة كبيسة)
        prev_aug = date(2023, 8, 31)
        self.assertEqual(get_six_month_anniversary(prev_aug), date(2024, 2, 29))
        self.assertTrue(is_eligible_calendar_months(prev_aug, date(2024, 2, 28)))
        self.assertFalse(is_eligible_calendar_months(prev_aug, date(2024, 2, 29)))

        # تاريخ مرجعي يسبق الامتحان غير صالح
        self.assertFalse(is_eligible_calendar_months(date(2026, 5, 10), date(2026, 4, 1)))

    # -----------------------------------------------------------------
    # 3. اختبارات محرك نقل النتائج السابقة
    # -----------------------------------------------------------------
    def test_find_eligible_previous_result(self):
        """فحص العثور على النتيجة المؤهلة وفق المعايير والشروط"""
        # امتحان سابق معتمد وناجح وتاريخه قبل 3 أشهر (صالح)
        old_order = PlacementExamOrder.objects.create(
            institute=self.institute1,
            year=2026,
            internal_order_number=1,
            signal_number='SIG-OLD',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 1, 1),
            exam_date=date(2026, 1, 15),
            status=PlacementExamStatus.APPROVED,
            is_confirmed=True
        )
        old_candidate = PlacementExamCandidate.objects.create(
            order=old_order,
            trainee=self.trainee,
            theory_score=Decimal('45.0'),
            practical_score=Decimal('35.0'),
            attendance_status=AttendanceStatus.PRESENT
        )
        # التأكد من نجاح السجل القديم واكتماله
        self.assertTrue(old_candidate.is_passed)
        self.assertEqual(old_candidate.total_score, Decimal('80.0'))

        # البحث بتاريخ طلب جديد في 1 أبريل 2026 (< 6 أشهر)
        result = find_eligible_previous_result(self.trainee, reference_date=date(2026, 4, 1))
        self.assertIsNotNone(result)
        self.assertEqual(result.id, old_candidate.id)

        # البحث بتاريخ بعد 7 أشهر (غير مؤهل)
        result_expired = find_eligible_previous_result(self.trainee, reference_date=date(2026, 8, 1))
        self.assertIsNone(result_expired)

    def test_ineligible_when_not_approved_or_failed(self):
        """لا تُنقل النتائج إذا كان الامتحان السابق غير معتمد أو كان راسباً"""
        # امتحان قيد التنفيذ (غير معتمد)
        unapproved_order = PlacementExamOrder.objects.create(
            institute=self.institute1,
            year=2026,
            internal_order_number=10,
            signal_number='SIG-UNAPP',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 1, 1),
            exam_date=date(2026, 1, 15),
            status=PlacementExamStatus.IN_PROGRESS
        )
        PlacementExamCandidate.objects.create(
            order=unapproved_order,
            trainee=self.trainee,
            theory_score=Decimal('45.0'),
            practical_score=Decimal('35.0'),
            attendance_status=AttendanceStatus.PRESENT
        )
        self.assertIsNone(find_eligible_previous_result(self.trainee, reference_date=date(2026, 3, 1)))

        # امتحان معتمد لكن راسب (40%)
        failed_order = PlacementExamOrder.objects.create(
            institute=self.institute1,
            year=2026,
            internal_order_number=11,
            signal_number='SIG-FAIL',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 1, 1),
            exam_date=date(2026, 1, 15),
            status=PlacementExamStatus.APPROVED,
            is_confirmed=True
        )
        failed_candidate = PlacementExamCandidate.objects.create(
            order=failed_order,
            trainee=self.trainee,
            theory_score=Decimal('20.0'),
            practical_score=Decimal('20.0'),
            attendance_status=AttendanceStatus.PRESENT
        )
        self.assertFalse(failed_candidate.is_passed)
        self.assertIsNone(find_eligible_previous_result(self.trainee, reference_date=date(2026, 3, 1)))

    def test_calculate_transferred_scores_proportional(self):
        """الاحتساب النسبي للدرجة وفق توزيع درجات الامتحان الحالي"""
        old_order = PlacementExamOrder.objects.create(
            institute=self.institute1,
            year=2026,
            internal_order_number=1,
            signal_number='SIG-OLD',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 1, 1),
            exam_date=date(2026, 1, 15),
            total_max_score=Decimal('100.0'),
            theory_max_score=Decimal('50.0'),
            practical_max_score=Decimal('50.0'),
            status=PlacementExamStatus.APPROVED
        )
        old_candidate = PlacementExamCandidate.objects.create(
            order=old_order,
            trainee=self.trainee,
            theory_score=Decimal('40.0'),
            practical_score=Decimal('40.0') # الإجمالي 80%
        )

        # امتحان جديد بتوزيع مختلف (نظري 60 وعملي 40)
        target_order = PlacementExamOrder.objects.create(
            institute=self.institute1,
            year=2026,
            internal_order_number=2,
            signal_number='SIG-NEW',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 3, 1),
            exam_date=date(2026, 3, 15),
            assessment_type=AssessmentType.THEORY_AND_PRACTICAL,
            theory_max_score=Decimal('60.0'),
            practical_max_score=Decimal('40.0'),
            total_max_score=Decimal('100.0')
        )

        calc = calculate_transferred_scores(old_candidate, target_order)
        # 80% من 60 = 48.0
        self.assertEqual(calc['theory_score'], Decimal('48.0'))
        # 80% من 40 = 32.0
        self.assertEqual(calc['practical_score'], Decimal('32.0'))
        # الإجمالي 80.0 والنسبة 80% والتقدير جيد جداً (ب)
        self.assertEqual(calc['total_score'], Decimal('80.0'))
        self.assertEqual(calc['percentage'], Decimal('80.00'))
        self.assertEqual(calc['grade_label'], 'جيد جداً (ب)')
        self.assertTrue(calc['is_passed'])

    def test_apply_transfer_and_ensure_previous_record_untouched(self):
        """نقل النتيجة بنجاح والتأكد التام من عدم تعديل سجل الامتحان السابق"""
        old_order = PlacementExamOrder.objects.create(
            institute=self.institute1,
            year=2026,
            internal_order_number=1,
            signal_number='SIG-OLD',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 1, 1),
            exam_date=date(2026, 1, 15),
            status=PlacementExamStatus.APPROVED
        )
        old_candidate = PlacementExamCandidate.objects.create(
            order=old_order,
            trainee=self.trainee,
            theory_score=Decimal('42.5'),
            practical_score=Decimal('42.5')
        )
        old_candidate_original_updated_at = old_candidate.updated_at
        old_total = old_candidate.total_score

        new_order = PlacementExamOrder.objects.create(
            institute=self.institute1,
            year=2026,
            internal_order_number=2,
            signal_number='SIG-NEW',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 3, 1),
            exam_date=date(2026, 3, 15)
        )
        new_candidate = PlacementExamCandidate.objects.create(
            order=new_order,
            trainee=self.trainee
        )

        # تطبيق النقل
        apply_transfer_to_candidate(new_candidate, old_candidate)

        # التحقق من بيانات السجل الحالي
        new_candidate.refresh_from_db()
        self.assertTrue(new_candidate.is_transferred)
        self.assertEqual(new_candidate.action_type, CandidateActionType.RETAIN)
        self.assertEqual(new_candidate.transfer_source_candidate, old_candidate)
        self.assertEqual(new_candidate.transferred_original_date, old_order.exam_date)
        self.assertEqual(new_candidate.transferred_original_score, old_total)

        # التحقق الصارم من عدم تعديل سجل الامتحان السابق
        old_candidate.refresh_from_db()
        self.assertEqual(old_candidate.total_score, old_total)
        self.assertEqual(old_candidate.updated_at, old_candidate_original_updated_at)

    def test_replace_transferred_result_on_resit(self):
        """استبدال النتيجة المنقولة بدرجات الامتحان الجديد عند رغبة الدارس في إعادة الاختبار"""
        old_order = PlacementExamOrder.objects.create(
            institute=self.institute1,
            year=2026,
            internal_order_number=1,
            signal_number='SIG-OLD',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 1, 1),
            exam_date=date(2026, 1, 15),
            status=PlacementExamStatus.APPROVED
        )
        old_candidate = PlacementExamCandidate.objects.create(
            order=old_order,
            trainee=self.trainee,
            theory_score=Decimal('30.0'),
            practical_score=Decimal('30.0') # 60%
        )

        new_order = PlacementExamOrder.objects.create(
            institute=self.institute1,
            year=2026,
            internal_order_number=2,
            signal_number='SIG-NEW',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 3, 1),
            exam_date=date(2026, 3, 15),
            theory_max_score=Decimal('50.0'),
            practical_max_score=Decimal('50.0'),
            total_max_score=Decimal('100.0')
        )
        new_candidate = PlacementExamCandidate.objects.create(
            order=new_order,
            trainee=self.trainee
        )

        # نقل النتيجة أولاً
        apply_transfer_to_candidate(new_candidate, old_candidate)
        self.assertTrue(new_candidate.is_transferred)
        self.assertEqual(new_candidate.total_score, Decimal('60.0'))

        # الدارس يعيد الامتحان ويحصل على درجة أعلى (45 نظري و 45 عملي = 90 ممتاز)
        replace_transferred_with_new_exam(
            new_candidate,
            theory_score=Decimal('45.0'),
            practical_score=Decimal('45.0')
        )

        new_candidate.refresh_from_db()
        self.assertFalse(new_candidate.is_transferred)
        self.assertEqual(new_candidate.action_type, CandidateActionType.EXAM)
        self.assertEqual(new_candidate.total_score, Decimal('90.0'))
        self.assertEqual(new_candidate.percentage, Decimal('90.00'))
        self.assertEqual(new_candidate.grade_label, 'ممتاز (أ)')
        self.assertTrue(new_candidate.is_passed)

        # التأكد من بقاء السجل السابق كما هو (60%)
        old_candidate.refresh_from_db()
        self.assertEqual(old_candidate.total_score, Decimal('60.0'))


class PlacementExamSaveDraftViewTests(TestCase):
    """اختبارات حفظ المسودة ورصد الدرجات للمعلمين والمشرفين في واجهة امتحانات تحديد المستوى"""

    def setUp(self):
        import json
        from django.test import Client
        from django.urls import reverse
        from apps.core.models import UserProfile, UserRole
        from apps.core.permissions import get_default_permissions_for_role

        self.json = json
        self.reverse = reverse
        self.client = Client()

        self.institute = Institute.objects.create(
            code='inst-draft',
            name='معهد النظم',
            parent_unit='القيادة'
        )
        self.instructor = Instructor.objects.create(
            institute=self.institute,
            military_number='554433',
            name='رائد أحمد علي',
            rank='رائد',
            category=InstructorCategory.OFFICER,
            force='القوات البرية',
            unit='معهد النظم'
        )
        self.instructor_user = User.objects.create_user(username='inst_grader', password='Password123!')
        matrix = get_default_permissions_for_role(UserRole.INSTRUCTOR)
        matrix['placement_exams']['grade'] = True
        matrix['placement_exams']['approve'] = False
        UserProfile.objects.update_or_create(
            user=self.instructor_user,
            defaults={
                'role': UserRole.INSTRUCTOR,
                'institute': self.institute,
                'instructor': self.instructor,
                'can_grade': True,
                'permissions_matrix': matrix,
            },
        )

        self.trainee1 = Trainee.objects.create(
            institute=self.institute,
            military_number='100101',
            name='دارس أول',
            category=TraineeCategory.OFFICER,
        )
        self.trainee2 = Trainee.objects.create(
            institute=self.institute,
            military_number='100102',
            name='دارس ثانٍ',
            category=TraineeCategory.OFFICER,
        )
        self.trainee3 = Trainee.objects.create(
            institute=self.institute,
            military_number='100103',
            name='دارس ثالث',
            category=TraineeCategory.OFFICER,
        )

        # امتحان سابق معتمد للدارس الثالث (نظري فقط) لاختبار الاحتفاظ أو إعادة الامتحان
        self.prev_order = PlacementExamOrder.objects.create(
            institute=self.institute,
            year=2026,
            internal_order_number=1,
            signal_number='SIG-PREV',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 2, 1),
            exam_date=date(2026, 2, 10),
            assessment_type=AssessmentType.THEORY_ONLY,
            theory_max_score=Decimal('100.0'),
            practical_max_score=Decimal('0.0'),
            total_max_score=Decimal('100.0'),
            status=PlacementExamStatus.APPROVED,
            is_confirmed=True,
        )
        self.prev_cand = PlacementExamCandidate.objects.create(
            order=self.prev_order,
            trainee=self.trainee3,
            theory_score=Decimal('70.0'),
            attendance_status=AttendanceStatus.PRESENT,
        )

        # الامتحان الحالي المؤكد الانعقاد
        self.order = PlacementExamOrder.objects.create(
            institute=self.institute,
            year=2026,
            internal_order_number=2,
            signal_number='SIG-CURR',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            receipt_date=date(2026, 4, 1),
            exam_date=date(2026, 4, 15),
            supervisor=self.instructor,
            assessment_type=AssessmentType.THEORY_AND_PRACTICAL,
            theory_max_score=Decimal('50.0'),
            practical_max_score=Decimal('50.0'),
            total_max_score=Decimal('100.0'),
            status=PlacementExamStatus.CONFIRMED,
            is_confirmed=True,
        )
        self.cand1 = PlacementExamCandidate.objects.create(order=self.order, trainee=self.trainee1)
        self.cand2 = PlacementExamCandidate.objects.create(order=self.order, trainee=self.trainee2)
        self.cand3 = PlacementExamCandidate.objects.create(order=self.order, trainee=self.trainee3)
        apply_transfer_to_candidate(self.cand3, self.prev_cand)

    def test_instructor_save_draft_persists_partial_absent_and_retake(self):
        """التحقق من عمل زر حفظ المسودة للمعلم وحفظ الدرجات الجزئية والغياب وإعادة الامتحان بشكل دائم"""
        self.client.force_login(self.instructor_user)
        url = self.reverse('training:placement_results_entry', kwargs={'exam_id': self.order.id})

        # 1. فتح الصفحة والتحقق من ظهور زر حفظ المسودة للمعلم
        res_get = self.client.get(url)
        self.assertEqual(res_get.status_code, 200)
        self.assertTrue(res_get.context['can_save_scores'])
        self.assertFalse(res_get.context['can_approve_scores'])
        self.assertContains(res_get, 'btnSaveDraftPlacementGrades')

        # 2. حفظ مسودة: الدارس 1 (درجة نظري فقط)، الدارس 2 (غائب)، الدارس 3 (إعادة امتحان بدرجات جديدة)
        payload = {
            'action': 'save',
            'is_approval': False,
            'grades': [
                {
                    'candidate_id': self.cand1.id,
                    'military_number': '100101',
                    'attendance_status': 'present',
                    'action_type': 'exam',
                    'is_transferred': False,
                    'theory': 42,
                    'practical': None,
                    'notes': 'مسودة نظري',
                },
                {
                    'candidate_id': self.cand2.id,
                    'military_number': '100102',
                    'attendance_status': 'absent',
                    'action_type': 'exam',
                    'is_transferred': False,
                    'theory': None,
                    'practical': None,
                    'notes': 'غائب عن الامتحان',
                },
                {
                    'candidate_id': self.cand3.id,
                    'military_number': '100103',
                    'attendance_status': 'present',
                    'action_type': 'retake',
                    'is_transferred': False,
                    'theory': 46,
                    'practical': 48,
                    'notes': 'تحسين درجة',
                },
            ],
        }
        res_post = self.client.post(
            url,
            data=self.json.dumps(payload),
            content_type='application/json',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(res_post.status_code, 200)
        self.assertTrue(res_post.json()['success'])

        # 3. التحقق من الحفظ الفعلي في قاعدة البيانات
        self.cand1.refresh_from_db()
        self.cand2.refresh_from_db()
        self.cand3.refresh_from_db()
        self.order.refresh_from_db()

        self.assertEqual(self.order.status, PlacementExamStatus.CONFIRMED)
        self.assertEqual(self.cand1.theory_score, Decimal('42.0'))
        self.assertIsNone(self.cand1.practical_score)
        self.assertFalse(self.cand1.is_graded)

        self.assertEqual(self.cand2.attendance_status, AttendanceStatus.ABSENT)
        self.assertEqual(self.cand2.total_score, Decimal('0.0'))

        self.assertFalse(self.cand3.is_transferred)
        self.assertEqual(self.cand3.action_type, CandidateActionType.EXAM)
        self.assertEqual(self.cand3.theory_score, Decimal('46.0'))
        self.assertEqual(self.cand3.practical_score, Decimal('48.0'))
        self.assertEqual(self.cand3.total_score, Decimal('94.0'))

        # 4. إعادة تحميل الصفحة والتحقق من بقاء القيم وعدم الكتابة فوقها بالنتيجة المنقولة أو فقدان الغياب
        res_reload = self.client.get(url)
        self.assertEqual(res_reload.status_code, 200)
        trainees_by_mil = {t['military_number']: t for t in res_reload.context['all_trainees']}

        self.assertEqual(trainees_by_mil['100101']['current_theory'], 42.0)
        self.assertIsNone(trainees_by_mil['100101']['current_practical'])
        self.assertEqual(trainees_by_mil['100102']['attendance_status'], 'absent')
        self.assertEqual(trainees_by_mil['100103']['action'], 'retake')
        self.assertEqual(trainees_by_mil['100103']['current_theory'], 46.0)
        self.assertEqual(trainees_by_mil['100103']['current_practical'], 48.0)
        self.assertContains(res_reload, 'data-attendance="absent"')

    def test_save_draft_retain_zero_practical_and_atomic_rollback(self):
        """التحقق من قبول الاحتفاظ بنتيجة منقولة (حتى مع عملي = 0) والتراجع الكامل عند وجود خطأ تحقق"""
        self.client.force_login(self.instructor_user)
        url = self.reverse('training:placement_results_entry', kwargs={'exam_id': self.order.id})

        # الاحتفاظ بنتيجة الدارس 3 مع إرسال practical: 0 من الواجهة
        res_ok = self.client.post(
            url,
            data=self.json.dumps({
                'action': 'save',
                'is_approval': False,
                'grades': [
                    {
                        'candidate_id': self.cand3.id,
                        'military_number': '100103',
                        'attendance_status': 'present',
                        'action_type': 'retain',
                        'is_transferred': True,
                        'theory': 35,
                        'practical': 0,
                        'notes': '',
                    }
                ],
            }),
            content_type='application/json',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(res_ok.status_code, 200)
        self.cand3.refresh_from_db()
        self.assertTrue(self.cand3.is_transferred)
        self.assertEqual(self.cand3.total_score, Decimal('70.0'))

        # التحقق من التراجع الذري الكامل إذا احتوت الدفعة على درجة غير صالحة في الصف الثاني
        res_err = self.client.post(
            url,
            data=self.json.dumps({
                'action': 'save',
                'is_approval': False,
                'grades': [
                    {
                        'candidate_id': self.cand1.id,
                        'military_number': '100101',
                        'attendance_status': 'present',
                        'action_type': 'exam',
                        'is_transferred': False,
                        'theory': 35,
                        'practical': 40,
                        'notes': 'لا يجب حفظها عند فشل الصف الثاني',
                    },
                    {
                        'candidate_id': self.cand2.id,
                        'military_number': '100102',
                        'attendance_status': 'present',
                        'action_type': 'exam',
                        'is_transferred': False,
                        'theory': 0,
                        'practical': 40,
                        'notes': '',
                    },
                ],
            }),
            content_type='application/json',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(res_err.status_code, 400)
        self.cand1.refresh_from_db()
        self.assertIsNone(self.cand1.theory_score)
        self.assertFalse(self.cand1.is_graded)


class PlacementExamSaveSignalAndSubjectTests(TestCase):
    """اختبارات رفع وعرض صورة الإشارة الرسمية واختيار المادة الامتحانية (حاسوب، شبكات، أمن)"""

    def setUp(self):
        import json
        import tempfile
        from django.test import Client
        from django.urls import reverse
        from apps.core.models import UserProfile, UserRole
        from apps.core.permissions import get_default_permissions_for_role

        self.json = json
        self.reverse = reverse
        self.client = Client()
        self.temp_media = tempfile.TemporaryDirectory()

        self.institute = Institute.objects.create(
            code='inst-signal',
            name='معهد نظم المعلومات',
            parent_unit='القيادة',
        )
        self.admin_user = User.objects.create_user(username='placement_admin', password='Password123!')
        matrix = get_default_permissions_for_role(UserRole.ADMIN)
        UserProfile.objects.update_or_create(
            user=self.admin_user,
            defaults={
                'role': UserRole.ADMIN,
                'institute': self.institute,
                'permissions_matrix': matrix,
            },
        )
        self.trainee = Trainee.objects.create(
            institute=self.institute,
            military_number='200201',
            name='محمد أحمد علي',
            category=TraineeCategory.OFFICER,
        )

    def tearDown(self):
        self.temp_media.cleanup()
        super().tearDown()

    def test_save_exam_with_signal_image_and_remove(self):
        """التحقق من رفع صورة الإشارة الرسمية وحفظها وإرجاع رابطها ثم إزالتها عند الطلب"""
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings

        self.client.force_login(self.admin_user)
        save_url = self.reverse('training:placement_exam_save_api')
        png_bytes = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde'
        signal_file = SimpleUploadedFile('signal_3154.png', png_bytes, content_type='image/png')

        with override_settings(MEDIA_ROOT=self.temp_media.name):
            res = self.client.post(
                save_url,
                data={
                    'signal_number': '3154',
                    'source_entity': 'سلاح المشاة',
                    'purpose': 'إداري ملحقية',
                    'classification': 'officers',
                    'receipt_date': '2026-11-24',
                    'exam_date': '2026-12-04',
                    'exam_time': '09:00',
                    'subject': 'شبكات',
                    'theory_max_grade': '50',
                    'practical_max_grade': '50',
                    'total_max_grade': '100',
                    'trainees': self.json.dumps([
                        {'military_number': '200201', 'name': 'محمد أحمد علي', 'rank': 'عميد'}
                    ]),
                    'official_signal_file': signal_file,
                },
            )
            self.assertEqual(res.status_code, 200)
            body = res.json()
            self.assertTrue(body['success'])
            order_data = body['order']
            self.assertTrue(order_data['official_request_image'])
            self.assertTrue(order_data['official_request_image_url'].endswith('.png'))
            self.assertIn('signal_3154', order_data['official_request_image_name'])
            self.assertEqual(order_data['subject'], 'شبكات')

            order = PlacementExamOrder.objects.get(id=body['order_id'])
            self.assertTrue(bool(order.official_signal_file))
            self.assertEqual(order.subject_name, 'شبكات')

            # التحقق من ظهور رابط الصورة في قائمة الامتحانات
            list_res = self.client.get(self.reverse('training:placement_exams_list'))
            self.assertEqual(list_res.status_code, 200)
            self.assertContains(list_res, order_data['official_request_image_url'])

            # إزالة المرفق الرسمي عند التعديل
            res_remove = self.client.post(
                save_url,
                data={
                    'id': str(order.id),
                    'db_id': str(order.id),
                    'signal_number': '3154',
                    'source_entity': 'سلاح المشاة',
                    'purpose': 'إداري ملحقية',
                    'classification': 'officers',
                    'receipt_date': '2026-11-24',
                    'exam_date': '2026-12-04',
                    'subject': 'أمن',
                    'theory_max_grade': '50',
                    'practical_max_grade': '50',
                    'total_max_grade': '100',
                    'trainees': self.json.dumps([
                        {'military_number': '200201', 'name': 'محمد أحمد علي', 'rank': 'عميد'}
                    ]),
                    'remove_official_signal_file': 'true',
                },
            )
            self.assertEqual(res_remove.status_code, 200)
            order.refresh_from_db()
            self.assertFalse(bool(order.official_signal_file))
            self.assertEqual(order.subject_name, 'أمن')
            self.assertFalse(res_remove.json()['order']['official_request_image'])

    def test_custom_subject_creation_and_reject_invalid_file(self):
        """التحقق من إمكانية إضافة امتحان/مادة جديدة وظهورها بالقائمة ورفض القيم الفارغة والملفات غير المصرح بها"""
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.client.force_login(self.admin_user)
        save_url = self.reverse('training:placement_exam_save_api')

        # 1. إضافة مادة امتحان جديدة مخصصة
        res_custom = self.client.post(
            save_url,
            data=self.json.dumps({
                'signal_number': '4001',
                'source_entity': 'سلاح المشاة',
                'purpose': 'آلية',
                'receipt_date': '2026-11-24',
                'exam_date': '2026-12-04',
                'subject': 'قواعد بيانات',
                'trainees': [{'military_number': '200201', 'name': 'محمد أحمد علي', 'rank': 'عميد'}],
            }),
            content_type='application/json',
        )
        self.assertEqual(res_custom.status_code, 200)
        self.assertTrue(res_custom.json()['success'])
        self.assertEqual(res_custom.json()['order']['subject'], 'قواعد بيانات')

        # التحقق من ظهور المادة المضافة ضمن قائمة المواد المتاحة في الصفحة
        list_res = self.client.get(self.reverse('training:placement_exams_list'))
        self.assertEqual(list_res.status_code, 200)
        self.assertIn('قواعد بيانات', list_res.context['available_subjects'])
        self.assertIn('حاسوب', list_res.context['available_subjects'])
        self.assertIn('شبكات', list_res.context['available_subjects'])
        self.assertIn('أمن', list_res.context['available_subjects'])

        # 2. رفض مادة فارغة (مسافات فقط)
        res_blank_sub = self.client.post(
            save_url,
            data=self.json.dumps({
                'signal_number': '4001',
                'source_entity': 'سلاح المشاة',
                'purpose': 'آلية',
                'receipt_date': '2026-11-24',
                'exam_date': '2026-12-04',
                'subject': '   ',
                'trainees': [{'military_number': '200201', 'name': 'محمد أحمد علي', 'rank': 'عميد'}],
            }),
            content_type='application/json',
        )
        self.assertEqual(res_blank_sub.status_code, 400)
        self.assertFalse(res_blank_sub.json()['success'])

        # 3. رفض ملف بصيغة غير مصرح بها
        bad_file = SimpleUploadedFile('malware.exe', b'MZ\x90\x00', content_type='application/octet-stream')
        res_bad_file = self.client.post(
            save_url,
            data={
                'signal_number': '4002',
                'source_entity': 'سلاح المشاة',
                'purpose': 'آلية',
                'receipt_date': '2026-11-24',
                'exam_date': '2026-12-04',
                'subject': 'حاسوب',
                'trainees': self.json.dumps([{'military_number': '200201', 'name': 'محمد أحمد علي', 'rank': 'عميد'}]),
                'official_signal_file': bad_file,
            },
        )
        self.assertEqual(res_bad_file.status_code, 400)
        self.assertFalse(res_bad_file.json()['success'])

    def test_subject_choices_and_previous_result_isolation_by_subject(self):
        """التحقق من دعم المواد الثلاث (حاسوب، شبكات، أمن) وعزل نقل النتائج السابقة حسب المادة"""
        from .views import get_candidate_previous_result

        # امتحان حاسوب معتمد وناجح للدارس
        comp_order = PlacementExamOrder.objects.create(
            institute=self.institute,
            year=2026,
            internal_order_number=1,
            signal_number='SIG-COMP',
            source_entity='سلاح المدرعات',
            purpose='آلية',
            subject_name='حاسوب',
            receipt_date=date(2026, 10, 1),
            exam_date=date(2026, 10, 10),
            status=PlacementExamStatus.APPROVED,
            is_confirmed=True,
        )
        PlacementExamCandidate.objects.create(
            order=comp_order,
            trainee=self.trainee,
            theory_score=Decimal('45.0'),
            practical_score=Decimal('45.0'),
            attendance_status=AttendanceStatus.PRESENT,
        )

        # امتحان شبكات جديد لنفس الدارس -> يجب ألا ينقل نتيجة الحاسوب
        net_order = PlacementExamOrder.objects.create(
            institute=self.institute,
            year=2026,
            internal_order_number=2,
            signal_number='SIG-NET',
            source_entity='سلاح الإشارة',
            purpose='دورة خارجية',
            subject_name='شبكات',
            receipt_date=date(2026, 11, 1),
            exam_date=date(2026, 11, 10),
            status=PlacementExamStatus.CONFIRMED,
            is_confirmed=True,
        )
        res_net = get_candidate_previous_result(
            self.trainee.military_number,
            current_order=net_order,
            receipt_date=net_order.receipt_date,
            subject_name=net_order.subject_name,
        )
        self.assertEqual(res_net['status'], 'none')

        # امتحان أمن جديد -> لا ينقل نتيجة الحاسوب أيضاً
        sec_order = PlacementExamOrder.objects.create(
            institute=self.institute,
            year=2026,
            internal_order_number=3,
            signal_number='SIG-SEC',
            source_entity='الاستخبارات',
            purpose='ملحق',
            subject_name='أمن',
            receipt_date=date(2026, 11, 5),
            exam_date=date(2026, 11, 15),
            status=PlacementExamStatus.CONFIRMED,
            is_confirmed=True,
        )
        res_sec = get_candidate_previous_result(
            self.trainee.military_number,
            current_order=sec_order,
            receipt_date=sec_order.receipt_date,
            subject_name=sec_order.subject_name,
        )
        self.assertEqual(res_sec['status'], 'none')

        # امتحان حاسوب آخر -> ينقل نتيجة الحاسوب السابقة بنجاح
        comp_order_2 = PlacementExamOrder.objects.create(
            institute=self.institute,
            year=2026,
            internal_order_number=4,
            signal_number='SIG-COMP-2',
            source_entity='سلاح المدرعات',
            purpose='ملحق',
            subject_name='حاسوب',
            receipt_date=date(2026, 11, 10),
            exam_date=date(2026, 11, 20),
            status=PlacementExamStatus.CONFIRMED,
            is_confirmed=True,
        )
        res_comp = get_candidate_previous_result(
            self.trainee.military_number,
            current_order=comp_order_2,
            receipt_date=comp_order_2.receipt_date,
            subject_name=comp_order_2.subject_name,
        )
        self.assertEqual(res_comp['status'], 'valid')
        self.assertEqual(res_comp['total'], 90.0)

        # التحقق من ظهور المادة المختارة في صفحة الرصد وكشف النتيجة
        self.client.force_login(self.admin_user)
        entry_res = self.client.get(self.reverse('training:placement_results_entry', kwargs={'exam_id': net_order.id}))
        self.assertEqual(entry_res.status_code, 200)
        self.assertContains(entry_res, 'شبكات')

        sheet_res = self.client.get(self.reverse('training:placement_results_sheet', kwargs={'exam_id': sec_order.id}))
        self.assertEqual(sheet_res.status_code, 200)
        self.assertContains(sheet_res, 'أمن')

