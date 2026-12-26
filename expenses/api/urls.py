from django.urls import include, path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("expenses", views.ExpenseViewSet, basename="api-expense")
router.register("budgets", views.BudgetViewSet, basename="api-budget")

urlpatterns = [
    path("auth/register/", views.RegisterView.as_view(), name="api-register"),
    path("auth/token/", views.LoginView.as_view(), name="api-token"),
    path("auth/token/refresh/", views.RefreshView.as_view(), name="api-token-refresh"),
    path("auth/logout/", views.LogoutView.as_view(), name="api-logout"),
    path("auth/me/", views.MeView.as_view(), name="api-me"),
    path("auth/password/", views.PasswordChangeView.as_view(), name="api-password"),
    path("summary/", views.SummaryView.as_view(), name="api-summary"),
    path("", include(router.urls)),
]
