"""App-level URL map: URL pattern -> view function. `name=` lets templates use {% url 'name' %}."""
from django.contrib.auth import views as auth_views
from django.urls import path

from . import planning, views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("expenses/", views.expense_list, name="expense_list"),
    path("expenses/add/", views.expense_add, name="expense_add"),
    path("expenses/<int:pk>/edit/", views.expense_edit, name="expense_edit"),
    path("expenses/<int:pk>/delete/", views.expense_delete, name="expense_delete"),
    path("summary/", views.summary, name="summary"),
    # Authentication: Django ships ready-made login/logout views.
    path("register/", views.register, name="register"),
    path("login/", auth_views.LoginView.as_view(), name="login"),  # it use the registration/login.html
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
]

urlpatterns += planning.urlpatterns
