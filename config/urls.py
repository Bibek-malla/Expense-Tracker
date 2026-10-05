"""Project-level URL map: sends admin/ to the admin site, everything else to our app."""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("expenses.urls")),
]
