from django.urls import path
from tenants import views

urlpatterns = [
    path("register/",         views.TenantRegisterView.as_view(), name="tenant_register"),
    path("register/success/", views.tenant_register_success,      name="tenant_register_success"),
]
