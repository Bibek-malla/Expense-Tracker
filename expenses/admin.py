from django.contrib import admin

from .models import Expense


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ("description", "amount", "category", "date", "user")
    list_filter = ("category", "payment_method")
    search_fields = ("description",)

admin.site.site_header = admin.site.site_title = "Cashflow"

from .models import Budget, Income, SavingsGoal

admin.site.register([Income, Budget, SavingsGoal])
