from django.urls import path
from . import views
from . import backup_views

urlpatterns = [
    # الصفحة الرئيسية والمصادقة
    path('', views.home_view, name='home'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('change-password-required/', views.force_password_change_view, name='force_password_change'),

    # إدارة السوبر أدمن المركزية
    path('super-admin/login/', views.super_admin_login_view, name='super_admin_login'),
    path('super-admin/logout/', views.super_admin_logout_view, name='super_admin_logout'),
    path('super-admin/', views.super_admin_dashboard_view, name='super_admin_dashboard'),
    path('super-admin/institutes/create/', views.super_admin_institute_create_view, name='super_admin_institute_create'),
    path('super-admin/institutes/<int:institute_id>/edit/', views.super_admin_institute_edit_view, name='super_admin_institute_edit'),
    path('super-admin/institutes/<int:institute_id>/toggle-status/', views.super_admin_institute_toggle_status_view, name='super_admin_institute_toggle_status'),
    path('super-admin/users/create/', views.super_admin_user_create_view, name='super_admin_user_create'),
    path('super-admin/users/<int:user_id>/edit/', views.super_admin_user_edit_view, name='super_admin_user_edit'),
    path('super-admin/switch/<int:institute_id>/', views.super_admin_switch_institute_view, name='super_admin_switch_institute'),
    path('super-admin/exit-switch/', views.super_admin_exit_switch_view, name='super_admin_exit_switch'),

    # بوابة القيادة والأدمن
    path('admin-portal/login/', views.admin_login_view, name='admin_login'),
    path('admin-portal/logout/', views.admin_logout_view, name='admin_logout'),
    path('admin-portal/dashboard/', views.admin_dashboard_view, name='admin_dashboard'),
    path('admin-dashboard/', views.admin_dashboard_view),

    # إدارة المستخدمين والصلاحيات
    path('admin-portal/users/create/', views.user_create_view, name='user_create'),
    path('admin-portal/users/<int:user_id>/edit/', views.user_edit_view, name='user_edit'),
    path('admin-portal/users/<int:user_id>/update-role/', views.user_update_role_view, name='user_update_role'),
    path('admin-portal/users/<int:user_id>/update-permissions-matrix/', views.user_update_permissions_matrix_view, name='user_update_permissions_matrix'),
    path('admin-portal/users/<int:user_id>/delete/', views.user_delete_view, name='user_delete'),
    path('admin-portal/users/<int:user_id>/toggle-active/', views.user_toggle_active_view, name='user_toggle_active'),
    path('admin-portal/api/permissions-matrix/', views.api_get_permissions_matrix_view, name='api_permissions_matrix'),

    # هوية وشعار وألوان النظام
    path('admin-portal/settings/system/', views.system_settings_update_view, name='system_settings_update'),

    # سجل النشاط والعمليات
    path('admin-portal/activity-log/clear/', views.admin_clear_activity_logs_view, name='admin_clear_activity_logs'),

    # إدارة القوائم المرجعية (Master-Detail)
    path('admin-portal/api/lookups/masters/', views.api_lookup_masters_view, name='api_lookup_masters'),
    path('admin-portal/api/lookups/masters/create/', views.api_lookup_master_create_view, name='api_lookup_master_create'),
    path('admin-portal/api/lookups/details/', views.api_lookup_details_view, name='api_lookup_details'),
    path('admin-portal/api/lookups/details/create/', views.api_lookup_detail_create_view, name='api_lookup_detail_create'),
    path('admin-portal/api/lookups/details/<int:detail_id>/update/', views.api_lookup_detail_update_view, name='api_lookup_detail_update'),
    path('admin-portal/api/lookups/details/<int:detail_id>/toggle/', views.api_lookup_detail_toggle_view, name='api_lookup_detail_toggle'),
    path('api/lookups/active/', views.api_active_lookups_view, name='api_active_lookups'),

    # منظومة النسخ الاحتياطي والاستعادة والتصدير المخصص
    path('admin-portal/backups/api/list/', backup_views.admin_backup_list_api_view, name='admin_backup_list_api'),
    path('admin-portal/backups/create/', backup_views.admin_backup_create_view, name='admin_backup_create'),
    path('admin-portal/backups/restore/', backup_views.admin_backup_restore_view, name='admin_backup_restore'),
    path('admin-portal/backups/download/<str:filename>/', backup_views.admin_backup_download_view, name='admin_backup_download'),
    path('admin-portal/backups/delete/<str:filename>/', backup_views.admin_backup_delete_view, name='admin_backup_delete'),
    path('admin-portal/backups/settings/', backup_views.admin_backup_settings_view, name='admin_backup_settings'),
    path('admin-portal/backups/export-table/', backup_views.admin_backup_table_export_view, name='admin_backup_table_export'),
]
