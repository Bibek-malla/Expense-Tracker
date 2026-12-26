"""Server-rendered pages. They use Django's session login (HttpOnly cookie + CSRF)."""
import uuid
from datetime import datetime

from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import RestrictedError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from . import services
from .forms import (AccountForm, BillForm, BudgetForm, CategoryForm, ContributionForm, GoalForm,
                    LoginForm, PayBillForm, ProfileForm, RegisterForm, TransactionFilterForm,
                    TransactionForm)
from .models import Account, Bill, Budget, Category, Goal, Receipt, Transaction
from .ratelimit import rate_limit


def mine(request, model):
    return model.objects.filter(user=request.user)


def own(request, model, pk):
    # Filtering by user means someone else's id is a 404.
    return get_object_or_404(model, pk=pk, user=request.user)


def back(request, fallback):
    target = request.POST.get("next", "")
    if url_has_allowed_host_and_scheme(target, {request.get_host()}, request.is_secure()):
        return redirect(target)
    return redirect(fallback)


def submit_id(request):
    try:
        return uuid.UUID(request.POST.get("submit_id", ""))
    except ValueError:
        return None


# --- sign in, sign up, profile ---------------------------------------------------

@method_decorator(rate_limit("login-ip", 30, 300), name="dispatch")
@method_decorator(rate_limit("login-account", 8, 300, field="username"), name="dispatch")
class LoginView(auth_views.LoginView):
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "You are logged in.")
        return response


class LogoutView(auth_views.LogoutView):
    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        messages.success(request, "You are logged out.")
        return response


@rate_limit("register", 5, 3600)
def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            form.save()
        except IntegrityError:  # two sign-ups at the same moment
            form.add_error(None, "That username or email is already taken.")
        else:
            messages.success(request, "Account created successfully. Please log in.")
            return redirect("login")
    return render(request, "registration/register.html", {"form": form})


def settings_context(request, **extra):
    return {
        "profile_form": extra.pop("profile_form", None) or ProfileForm(instance=User.objects.get(
            pk=request.user.pk), auto_id="profile_%s"),
        "category_form": extra.pop("category_form", None) or CategoryForm(request.user, auto_id="category_%s"),
        "categories": mine(request, Category),
        **extra,
    }


@method_decorator(rate_limit("password", 10, 600), name="dispatch")
class PasswordChangeView(auth_views.PasswordChangeView):
    """The settings page. POSTing to it changes the password."""

    template_name = "registration/account.html"
    success_url = reverse_lazy("account")

    def get_context_data(self, **kwargs):
        return super().get_context_data(**settings_context(self.request, **kwargs))

    def form_valid(self, form):
        messages.success(self.request, "Password changed.")
        return super().form_valid(form)


def render_settings(request, **forms_with_errors):
    return render(request, "registration/account.html",
                  settings_context(request, form=PasswordChangeForm(request.user), **forms_with_errors))


@login_required
@require_POST
def profile_update(request):
    # A fresh copy, so invalid input never shows up as the current username.
    form = ProfileForm(request.POST, instance=User.objects.get(pk=request.user.pk),
                       auto_id="profile_%s")
    if form.is_valid():
        try:
            form.save()
        except IntegrityError:
            form.add_error(None, "That username or email is already taken.")
        else:
            messages.success(request, "Profile updated.")
            return redirect("account")
    return render_settings(request, profile_form=form)


@login_required
@require_POST
def category_add(request):
    form = CategoryForm(request.user, request.POST, auto_id="category_%s")
    if form.is_valid():
        form.save()
        messages.success(request, "Category added.")
        return redirect("account")
    return render_settings(request, category_form=form)


@login_required
@require_POST
def category_delete(request, pk):
    services.delete_category(own(request, Category, pk))
    messages.success(request, "Category removed. Its records are now under Other.")
    return redirect("account")


# --- dashboard and analytics -----------------------------------------------------

@login_required
def dashboard(request):
    return render(request, "dashboard.html", services.overview(request.user))


@login_required
def summary(request):
    today = timezone.localdate()
    try:
        month = datetime.strptime(request.GET.get("month", ""), "%Y-%m").date()
        if not 2000 <= month.year <= 2100:
            month = services.add_months(today, 0)
    except ValueError:
        month = services.add_months(today, 0)
    return render(request, "summary.html", {
        "month": month,
        "previous_month": services.add_months(month, -1),
        "next_month": services.add_months(month, 1) if month < services.add_months(today, 0) else None,
        **services.analytics(request.user, month, today),
    })


# --- transactions ----------------------------------------------------------------

def filtered(request):
    form = TransactionFilterForm(request.user, request.GET)
    form.is_valid()  # invalid values are simply left out of cleaned_data
    return form, services.filter_expenses(mine(request, Transaction), form.cleaned_data)


def paginate(request, queryset):
    """A page of transactions with everything the list template needs."""
    page = Paginator(queryset.select_related("account", "to_account", "receipt").defer("receipt__data"),
                     15).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    services.attach_category_names(page.object_list, services.category_names(request.user))
    return {"page": page, "expenses": page.object_list, "querystring": params.urlencode()}


@login_required
def expense_list(request):
    form, queryset = filtered(request)
    listing = paginate(request, queryset)
    return render(request, "expense_list.html", {
        "form": form,
        **services.flow(queryset),
        **listing,
        "is_filtered": any(request.GET.get(k) for k in ("q", "kind", "category", "account", "date_from", "date_to")),
    })


@login_required
@require_GET
def expense_export(request):
    """The original export (spending only), kept for old bookmarks."""
    _, queryset = filtered(request)
    return services.csv_response(queryset.filter(kind="expense"), services.category_names(request.user))


@login_required
@require_GET
def transaction_export(request):
    _, queryset = filtered(request)
    return services.transactions_csv(queryset, services.category_names(request.user))


def budget_warnings(request, item):
    """Say so right away when a new expense pushes a budget past its alert level."""
    if item.kind != "expense":
        return
    today = timezone.localdate()
    for b in services.budget_status(request.user, today):
        start, end = services.period_bounds(b["period"], today)
        if b["state"] != "ok" and b["category"] in (item.category, Budget.OVERALL) and start <= item.date < end:
            detail = f"over by Rs. {b['over_by']:,.2f}" if b["state"] == "over" else f"{b['percent']}% used"
            messages.warning(request, f"{b['name']} {b['period']} budget: {detail}.")


@login_required
def expense_add(request):
    initial = {"date": timezone.localdate()}
    if request.GET.get("kind") in dict(Transaction.KINDS):
        initial["kind"] = request.GET["kind"]
    source = request.GET.get("repeat", "")
    if source.isdigit():  # "Repeat": same details, today's date
        old = own(request, Transaction, source)
        initial.update(kind=old.kind, amount=old.amount, description=old.description, notes=old.notes,
                       payment_method=old.payment_method, account=old.account_id, to_account=old.to_account_id,
                       category=f"income:{old.category}" if old.kind == "income" else old.category)
    for field in ("account", "to_account"):
        if request.GET.get(field, "").isdigit():
            initial[field] = int(request.GET[field])
    initial.setdefault("kind", "expense")
    form = TransactionForm(request.user, request.POST or None, request.FILES or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        form.instance.submit_id = submit_id(request)
        try:
            item = form.save()
        except IntegrityError:
            token = form.instance.submit_id
            if not (token and mine(request, Transaction).filter(submit_id=token).exists()):
                raise
            messages.info(request, "That form was already saved, so nothing new was added.")
            return redirect("expense_list")
        messages.success(request, f"{item.get_kind_display()} added.")
        budget_warnings(request, item)
        if "another" in request.POST:
            return redirect("expense_add")
        return back(request, "expense_list")
    return render(request, "expense_form.html", {"form": form, "title": "Add transaction", "is_new": True})


@login_required
def expense_edit(request, pk):
    item = own(request, Transaction, pk)
    kind_name = item.get_kind_display().lower()
    form = TransactionForm(request.user, request.POST or None, request.FILES or None, instance=item)
    if request.method == "POST" and form.is_valid():
        item = form.save()
        messages.success(request, f"{item.get_kind_display()} updated.")
        budget_warnings(request, item)
        return redirect("expense_list")
    return render(request, "expense_form.html", {"form": form, "title": f"Edit {kind_name}", "item": item})


@login_required
def expense_delete(request, pk):
    item = own(request, Transaction, pk)
    if request.method == "POST":
        kind_name = item.get_kind_display()
        item.delete()
        messages.success(request, f"{kind_name} deleted.")
        return redirect("expense_list")
    return render(request, "expense_confirm_delete.html",
                  {"expense": item, "pays_bill": item.bill_payments.exists()})


@login_required
def receipt(request, pk):
    found = get_object_or_404(Receipt, transaction_id=pk, transaction__user=request.user)
    response = HttpResponse(bytes(found.data), content_type=found.content_type)
    response["Content-Disposition"] = f'attachment; filename="{found.filename}"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


# --- accounts --------------------------------------------------------------------

@login_required
def accounts(request):
    form = AccountForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Account added.")
        return redirect("accounts")
    rows = services.accounts_with_balances(request.user, include_archived=True)
    return render(request, "accounts.html", {
        "form": form,
        "accounts": rows,
        "total_balance": sum((a.balance for a in rows if not a.archived), services.ZERO),
        "active_count": sum(1 for a in rows if not a.archived),
        "unassigned": mine(request, Transaction).filter(account__isnull=True).count(),
    })


@login_required
def account_detail(request, pk):
    account = own(request, Account, pk)
    form = AccountForm(request.user, request.POST or None,
                       instance=Account.objects.get(pk=account.pk))
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Account updated.")
        return redirect("account_detail", pk=pk)
    balance = next(a.balance for a in services.accounts_with_balances(request.user, True) if a.pk == account.pk)
    history = services.filter_expenses(mine(request, Transaction), {"account": account.pk})
    return render(request, "account_detail.html", {
        "account": account, "form": form, "balance": balance,
        "has_history": history.exists(), **paginate(request, history),
    })


@login_required
@require_POST
def account_action(request, pk, action):
    account = own(request, Account, pk)
    if action == "delete":
        try:
            account.delete()
        except RestrictedError:
            messages.error(request, "This account has transactions, so it was not deleted. Archive it instead.")
            return redirect("account_detail", pk=pk)
        messages.success(request, "Account deleted.")
    else:
        account.archived = action == "archive"
        account.save(update_fields=["archived"])
        messages.success(request, "Account archived." if account.archived else "Account restored.")
    return redirect("accounts")


# --- budgets ---------------------------------------------------------------------

@login_required
def budgets(request):
    form = BudgetForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        # Saving the same category and period again replaces its limit.
        Budget.objects.update_or_create(
            user=request.user, category=data["category"], period=data["period"],
            defaults={"amount": data["amount"], "alert_percent": data["alert_percent"]},
        )
        messages.success(request, "Budget saved.")
        return redirect("budgets")
    overview = services.overview(request.user)
    return render(request, "budgets.html", {"form": form, **{k: overview[k] for k in (
        "budgets", "today", "safe_daily", "safe_basis", "bills_this_month", "days_left", "balance")}})


@login_required
@require_POST
def budget_delete(request, pk):
    own(request, Budget, pk).delete()
    messages.success(request, "Budget removed.")
    return redirect("budgets")


# --- bills -----------------------------------------------------------------------

@login_required
def bills(request):
    form = BillForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Bill added.")
        return redirect("bills")
    rows = services.bills_due(request.user)
    for bill in rows:
        bill.pay_form = PayBillForm(request.user, auto_id=f"pay{bill.pk}_%s", initial={
            "due_date": bill.next_due, "paid_on": timezone.localdate(), "account": bill.account_id})
    return render(request, "bills.html", {
        "form": form, "bills": rows,
        "finished": mine(request, Bill).filter(active=False),
    })


@login_required
def bill_edit(request, pk):
    bill = own(request, Bill, pk)
    form = BillForm(request.user, request.POST or None, instance=bill)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Bill updated.")
        return redirect("bills")
    return render(request, "bill_form.html", {
        "form": form, "bill": Bill.objects.get(pk=pk), "payments": bill.payments.select_related("transaction")[:12]})


@login_required
@require_POST
def bill_pay(request, pk):
    own(request, Bill, pk)
    form = PayBillForm(request.user, request.POST)
    if not form.is_valid():
        messages.error(request, "The bill was not marked as paid. Check the date and account.")
    else:
        try:
            paid = services.pay_bill(request.user, pk, **form.cleaned_data)
        except services.ActionError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"{paid.description} marked as paid. An expense was recorded.")
            budget_warnings(request, paid)
    return back(request, "bills")


@login_required
@require_POST
def bill_delete(request, pk):
    own(request, Bill, pk).delete()
    messages.success(request, "Bill deleted. Payments already recorded are kept.")
    return redirect("bills")


# --- goals -----------------------------------------------------------------------

@login_required
def goals(request):
    form = GoalForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Goal added.")
        return redirect("goals")
    return render(request, "goals.html", {"form": form, "goals": services.goals_with_progress(request.user)})


@login_required
def goal_detail(request, pk):
    own(request, Goal, pk)
    action = request.POST.get("action")
    form = GoalForm(request.user, request.POST if action == "edit" else None,
                    instance=Goal.objects.get(pk=pk))
    contribution = ContributionForm(request.POST if action == "contribute" else None)
    if action == "edit" and form.is_valid():
        form.save()
        messages.success(request, "Goal updated.")
        return redirect("goal_detail", pk=pk)
    if action == "contribute" and contribution.is_valid():
        data = contribution.cleaned_data
        try:
            services.contribute(request.user, pk, data["amount"], data["date"], data["note"], submit_id(request))
        except services.ActionError as error:
            contribution.add_error("amount", str(error))
        else:
            messages.success(request, "Savings updated.")
            return redirect("goal_detail", pk=pk)
    goal = next(g for g in services.goals_with_progress(request.user) if g.pk == pk)
    return render(request, "goal_detail.html", {
        "goal": goal, "form": form, "contribution": contribution, "history": goal.contributions.all()[:50]})


@login_required
@require_POST
def goal_delete(request, pk):
    own(request, Goal, pk).delete()
    messages.success(request, "Goal deleted.")
    return redirect("goals")
