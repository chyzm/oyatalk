from django.urls import path
from dashboard import views

urlpatterns = [
    path("login/",           views.PlatformLoginView.as_view(),  name="platform_login"),
    path("logout/",          views.PlatformLogoutView.as_view(), name="platform_logout"),
    path("pharmacy/",        views.pharmacy_dashboard, name="pharmacy_dashboard"),
    path("pharmacy/orders/", views.pharmacy_orders,    name="pharmacy_orders"),
    path("pharmacy/order/<uuid:order_id>/update/", views.update_order_status, name="update_order_status"),
    path("doctor/",          views.doctor_dashboard,      name="doctor_dashboard"),
    path("doctor/queue-status/", views.doctor_queue_status, name="doctor_queue_status"),
    path("doctor/consult/<uuid:session_id>/", views.consult_detail, name="consult_detail"),
    path("doctor/reply/",    views.doctor_reply,       name="doctor_reply"),
    path("doctor/consult/<uuid:session_id>/prescription/", views.download_prescription, name="download_prescription"),
]
