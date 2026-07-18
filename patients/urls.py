from django.urls import path
from patients import views

urlpatterns = [
    path("register/",       views.PatientRegisterView.as_view(), name="patient_register"),
    path("login/",          views.PatientLoginView.as_view(),    name="patient_login"),
    path("logout/",         views.PatientLogoutView.as_view(),   name="patient_logout"),
    path("verify-email/",   views.VerifyEmailView.as_view(),     name="patient_verify_email"),
    path("link-whatsapp/",  views.LinkWhatsAppView.as_view(),    name="patient_link_whatsapp"),
    path("",                views.patient_dashboard,             name="patient_dashboard"),
]
