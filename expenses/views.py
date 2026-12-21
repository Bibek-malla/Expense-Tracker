"""views.py - the Python code that runs when a URL is visited."""

from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.core.paginator import Paginator
from django.db.models import Sum
from django.db.models.functions import TruncMonth
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date

from .finance import budget_status, total as sum_of
from .forms import ExpenseForm
from .models import Expense


# small helper functions


def category_totals(expenses):
    """Total spent per category, biggest first, with a % share for the bars."""
    names = dict(Expense.CATEGORY_CHOICES)
    # values("category") + annotate(Sum) = SQL "GROUP BY category"
    rows = list(
        expenses.values("category").annotate(total=Sum("amount")).order_by("-total")
    )
    grand_total = sum(r["total"] for r in rows)
    return [
        {
            "name": names.get(r["category"], r["category"]),
            "total": r["total"],
            "percent": round(r["total"] / grand_total * 100) if grand_total else 0,
        }
        for r in rows
    ]


def monthly_totals(expenses, limit=12):
    """Total per month (oldest -> newest), keeping only the last `limit` months."""
    rows = (
        expenses.annotate(month=TruncMonth("date"))
        .values("month")
        .annotate(total=Sum("amount"))
        .order_by("month")
    )
    rows = list(rows)[-limit:]
    return [{"label": r["month"].strftime("%b %Y"), "total": r["total"]} for r in rows]


def chart_data(rows, label_key):
    """Turn rows into {"labels": [...], "values": [...]} for JavaScript."""
    return {
        "labels": [r[label_key] for r in rows],
        "values": [float(r["total"]) for r in rows],  # Decimal -> float for JSON
    }


def safe_date(text):
    """Convert '2026-10-04' to a date, or None if it is empty/invalid."""
    try:
        return parse_date(text)
    except ValueError:
        return None


# authentication


def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    if request.method == "POST":
        form = UserCreationForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Account created. Please log in.")
            return redirect("login")
    else:
        form = UserCreationForm()
    return render(request, "registration/register.html", {"form": form})


# dashboard & summary


@login_required  # anonymous visitors are redirected to the login page
def dashboard(request):
    # EVERY query starts from filter(user=request.user): this is what keeps
    # each user's data private.
    mine = Expense.objects.filter(user=request.user)
    today = timezone.localdate()

    total = mine.aggregate(t=Sum("amount"))["t"] or 0
    month_total = (
        mine.filter(date__year=today.year, date__month=today.month).aggregate(
            t=Sum("amount")
        )["t"]
        or 0
    )
    monthly = monthly_totals(mine, limit=6)
    this_month = today.replace(day=1)
    last_month = (this_month - timedelta(days=1)).replace(day=1)
    income = sum_of(request.user.incomes.filter(date__year=today.year, date__month=today.month))
    previous = sum_of(mine.filter(date__year=last_month.year, date__month=last_month.month))
    net = income - month_total

    return render(
        request,
        "dashboard.html",
        {
            "income": income,
            "net": net,
            "savings_rate": round(net * 100 / income) if income else None,
            "previous": previous,
            "alerts": [b for b in budget_status(request.user, this_month) if b.status != "ok"],
            "goals": request.user.goals.all()[:3],
            "total": total,
            "month_total": month_total,
            "count": mine.count(),
            "recent": mine[:5],
            "categories": category_totals(mine),
            "monthly_chart": chart_data(monthly, "label"),
        },
    )


@login_required
def summary(request):
    mine = Expense.objects.filter(user=request.user)
    categories = category_totals(mine)
    monthly = monthly_totals(mine, limit=12)
    return render(
        request,
        "summary.html",
        {
            "total": mine.aggregate(t=Sum("amount"))["t"] or 0,
            "categories": categories,
            "monthly_rows": monthly[::-1],  # newest month first in the table
            "monthly_chart": chart_data(monthly, "label"),
            "category_chart": chart_data(categories, "name"),
        },
    )


# expense CRUD (Create, Read, Update, Delete)


@login_required
def expense_list(request):
    expenses = Expense.objects.filter(user=request.user)

    # Read the search/filter/sort choices from the URL (?q=...&category=...)
    q = request.GET.get("q", "").strip()
    category = request.GET.get("category", "")
    date_from = request.GET.get("date_from", "")
    date_to = request.GET.get("date_to", "")
    sort = request.GET.get("sort", "newest")

    if q:
        expenses = expenses.filter(
            description__icontains=q
        )  # case-insensitive "contains"
    if category:
        expenses = expenses.filter(category=category)
    if safe_date(date_from):
        expenses = expenses.filter(date__gte=safe_date(date_from))
    if safe_date(date_to):
        expenses = expenses.filter(date__lte=safe_date(date_to))

    sort_options = {
        "newest": ["-date", "-id"],
        "oldest": ["date", "id"],
        "highest": ["-amount", "-id"],
        "lowest": ["amount", "id"],
    }
    expenses = expenses.order_by(*sort_options.get(sort, sort_options["newest"]))

    query = request.GET.copy()
    query.pop("page", None)

    return render(
        request,
        "expense_list.html",
        {
            "expenses": Paginator(expenses, 20).get_page(request.GET.get("page")),
            "query": query.urlencode(),
            "filtered_total": expenses.aggregate(t=Sum("amount"))["t"] or 0,
            "categories": Expense.CATEGORY_CHOICES,
            "q": q,
            "category": category,
            "date_from": date_from,
            "date_to": date_to,
            "sort": sort,
        },
    )


@login_required
def expense_add(request):
    if request.method == "POST":
        form = ExpenseForm(request.POST)
        if form.is_valid():
            expense = form.save(commit=False)  # build the object but don't save yet
            expense.user = request.user  # attach the logged-in user
            expense.save()
            messages.success(request, "Expense added.")
            return redirect("expense_list")
    else:
        form = ExpenseForm()
    return render(request, "expense_form.html", {"form": form, "title": "Add expense"})


@login_required
def expense_edit(request, pk):
    # Looking up by pk AND user means another user's id gives a 404 page.
    expense = get_object_or_404(Expense, pk=pk, user=request.user)
    if request.method == "POST":
        form = ExpenseForm(request.POST, instance=expense)
        if form.is_valid():
            form.save()
            messages.success(request, "Expense updated.")
            return redirect("expense_list")
    else:
        form = ExpenseForm(instance=expense)
    return render(request, "expense_form.html", {"form": form, "title": "Edit expense"})


@login_required
def expense_delete(request, pk):
    expense = get_object_or_404(Expense, pk=pk, user=request.user)
    if (
        request.method == "POST"
    ):  # deleting only happens on a POST (never a plain link click)
        expense.delete()
        messages.success(request, "Expense deleted.")
        return redirect("expense_list")
    return render(request, "expense_confirm_delete.html", {"expense": expense})
