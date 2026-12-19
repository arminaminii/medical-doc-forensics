"""Root URL configuration for MedForensics v6 Django backend."""

from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "پنل مدیریت سامانه جرم‌شناسی اسناد درمانی (MedForensics v6)"
admin.site.site_title = "مدیریت MedForensics"
admin.site.index_title = "پرونده‌های بررسی‌شده و بازخورد کارشناسان"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("webapp.forensics_web.urls")),
]
