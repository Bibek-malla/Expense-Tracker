from django.contrib import admin

from .models import Account, Bill, Budget, Category, Expense, Goal, Transaction


@admin.register(Expense, Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ("description", "kind", "amount", "category", "date", "user")
    list_filter = ("kind", "payment_method")
    list_select_related = ("user",)  # one JOIN instead of one query per row
    search_fields = ("description", "user__username")
    raw_id_fields = ("user", "account", "to_account")
    date_hierarchy = "date"


@admin.register(Budget)
class BudgetAdmin(admin.ModelAdmin):
    list_display = ("user", "category", "amount")
    list_select_related = ("user",)
    raw_id_fields = ("user",)


for model in (Account, Category, Bill, Goal):
    admin.site.register(model, type(f"{model.__name__}Admin", (admin.ModelAdmin,), {
        "list_display": ("__str__", "user"), "list_select_related": ("user",), "raw_id_fields": ("user",)}))
