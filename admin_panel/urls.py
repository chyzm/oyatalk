from django.urls import path
from admin_panel import views

urlpatterns = [
    path("",                          views.admin_dashboard,     name="admin_dashboard"),
    path("login/",                    views.AdminLoginView.as_view(), name="admin_login"),
    path("logout/",                   views.AdminLogoutView.as_view(), name="admin_logout"),
    # Tenants
    path("tenants/",                  views.tenant_list,         name="admin_tenant_list"),
    path("tenants/<uuid:tenant_id>/", views.tenant_detail,       name="admin_tenant_detail"),
    path("tenants/<uuid:tenant_id>/action/", views.tenant_kyc_action, name="admin_tenant_action"),
    # KYC
    path("kyc/",                      views.kyc_queue,           name="admin_kyc_queue"),
    path("kyc/<uuid:doc_id>/action/", views.kyc_doc_action,      name="admin_kyc_doc_action"),
    # Patients
    path("patients/",                 views.patient_list,        name="admin_patient_list"),
    path("patients/<uuid:patient_id>/", views.patient_detail,    name="admin_patient_detail"),
    # Calls
    path("calls/",                    views.call_logs,           name="admin_call_logs"),
    # Users
    path("users/",                    views.platform_users,      name="admin_platform_users"),
    path("users/<uuid:user_id>/toggle/", views.toggle_user_active, name="admin_toggle_user"),
    # Audit
    path("audit/",                    views.audit_log_view,      name="admin_audit_log"),
]
