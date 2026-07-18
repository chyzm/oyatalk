from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.shortcuts import render

def homepage(request):
    return render(request, "home.html")

urlpatterns = [
    path("", homepage, name="home"),
    path("django-admin/", admin.site.urls),
    path("webhook/",       include("whatsapp_bot.urls")),
    path("account/",       include("patients.urls")),
    path("dashboard/",     include("dashboard.urls")),
    path("admin/",         include("admin_panel.urls")),
    path("onboard/",       include("tenants.urls")),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
