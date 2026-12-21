"""Money calculations shared by the dashboard and budget pages."""
from decimal import Decimal

from django.db.models import Sum


def total(queryset):
    return queryset.aggregate(t=Sum("amount"))["t"] or Decimal("0")


def budget_status(user, month):
    """Budgets for `month` with actual spending. Two queries, however many budgets."""
    rows = (user.expenses.filter(date__year=month.year, date__month=month.month)
            .values("category").annotate(t=Sum("amount")).order_by())
    spent = {r["category"]: r["t"] for r in rows}
    spent[""] = sum(spent.values(), Decimal("0"))
    budgets = list(user.budgets.filter(month=month))
    for b in budgets:
        b.name = b.get_category_display() if b.category else "Overall"
        b.spent = spent.get(b.category, Decimal("0"))
        b.remaining = b.amount - b.spent
        b.over_by = -b.remaining
        b.percent = int(b.spent * 100 / b.amount)
        if b.spent > b.amount:
            b.status = "over"
        else:
            b.status = "near" if b.spent * 100 >= b.amount * 80 else "ok"
    return budgets
