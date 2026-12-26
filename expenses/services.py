"""Queries and calculations shared by the web pages and the API.

Every function starts from the signed-in user's rows. Money is always Decimal and
the database does the adding up.

"Spending" means expenses minus refunds. Transfers are never income or spending.
"""
import calendar
import csv
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction as db_transaction
from django.db.models import Count, Q, Sum
from django.db.models.functions import ExtractWeekDay, TruncMonth
from django.http import HttpResponse
from django.utils import timezone

from .models import (EXPENSE_CATEGORIES, INCOME_CATEGORIES, Account, Bill, BillPayment, Budget,
                     Category, Expense, Goal, Transaction)

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
SORT_OPTIONS = {
    "newest": ["-date", "-id"],
    "oldest": ["date", "id"],
    "highest": ["-amount", "-id"],
    "lowest": ["amount", "id"],
}
EXPENSE_Q = Q(kind=Transaction.EXPENSE)
REFUND_Q = Q(kind=Transaction.REFUND)
INCOME_Q = Q(kind=Transaction.INCOME)


class ActionError(Exception):
    """A request that is understood but must be refused. The message is shown to the user."""


def add_months(day, count):
    """First day of the month `count` months away from `day`."""
    index = day.year * 12 + day.month - 1 + count
    return date(index // 12, index % 12 + 1, 1)


def week_start(day):
    """Weeks run Sunday to Saturday."""
    return day - timedelta(days=(day.weekday() + 1) % 7)


def money(value):
    return value.quantize(CENT)


# --- categories -----------------------------------------------------------------

def category_choices(user, kind):
    """(key, name) pairs for spending or income, built-in first, then the user's own."""
    built_in = INCOME_CATEGORIES if kind == "income" else EXPENSE_CATEGORIES
    custom = [(c.key, c.name) for c in Category.objects.filter(user=user, kind=kind)] if user else []
    return list(built_in) + custom


def category_names(user):
    names = dict(INCOME_CATEGORIES + EXPENSE_CATEGORIES)
    names.update({c.key: c.name for c in Category.objects.filter(user=user)})
    names[Budget.OVERALL] = "All spending"
    return names


def attach_category_names(transactions, names):
    for item in transactions:
        item.category_name = names.get(item.category, "Transfer" if item.kind == "transfer" else "Other")
    return transactions


def delete_category(category):
    """Move anything using the category to "Other", then remove it."""
    with db_transaction.atomic():
        Transaction.objects.filter(user=category.user, category=category.key).update(category="other")
        Bill.objects.filter(user=category.user, category=category.key).update(category="other")
        Budget.objects.filter(user=category.user, category=category.key).delete()
        category.delete()


# --- transactions ---------------------------------------------------------------

def filter_expenses(queryset, data):
    """Apply already-validated search, filter and sort choices."""
    if data.get("q"):
        queryset = queryset.filter(Q(description__icontains=data["q"]) | Q(notes__icontains=data["q"]))
    if data.get("kind"):
        queryset = queryset.filter(kind=data["kind"])
    if data.get("category"):
        queryset = queryset.filter(category=data["category"])
    if data.get("account"):
        queryset = queryset.filter(Q(account_id=data["account"]) | Q(to_account_id=data["account"]))
    if data.get("date_from"):
        queryset = queryset.filter(date__gte=data["date_from"])
    if data.get("date_to"):
        queryset = queryset.filter(date__lte=data["date_to"])
    return queryset.order_by(*SORT_OPTIONS.get(data.get("sort"), SORT_OPTIONS["newest"]))


def flow(queryset):
    """Income and net spending of a set of transactions, in one query."""
    row = queryset.aggregate(
        income=Sum("amount", filter=INCOME_Q, default=ZERO),
        expense=Sum("amount", filter=EXPENSE_Q, default=ZERO),
        refund=Sum("amount", filter=REFUND_Q, default=ZERO),
        count=Count("id"),
    )
    row["spent"] = row["expense"] - row["refund"]
    return row


def spent_by_category(queryset):
    rows = (queryset.filter(EXPENSE_Q | REFUND_Q).values("category")
            .annotate(expense=Sum("amount", filter=EXPENSE_Q, default=ZERO),
                      refund=Sum("amount", filter=REFUND_Q, default=ZERO))
            .order_by())
    return {r["category"]: r["expense"] - r["refund"] for r in rows}


def category_totals(queryset, names):
    spent = {key: total for key, total in spent_by_category(queryset).items() if total > 0}
    grand_total = sum(spent.values(), ZERO)
    return [
        {"key": key, "name": names.get(key, "Other"), "total": total,
         "percent": round(total / grand_total * 100)}
        for key, total in sorted(spent.items(), key=lambda pair: -pair[1])
    ]


def monthly_totals(queryset, months, today):
    """One entry per month, including empty months, oldest first. total = net spending."""
    start = add_months(today, 1 - months)
    rows = (
        queryset.filter(date__gte=start, date__lt=add_months(today, 1))
        .annotate(month=TruncMonth("date"))
        .values("month")
        .annotate(income=Sum("amount", filter=INCOME_Q, default=ZERO),
                  expense=Sum("amount", filter=EXPENSE_Q, default=ZERO),
                  refund=Sum("amount", filter=REFUND_Q, default=ZERO))
        .order_by("month")
    )
    found = {r["month"]: r for r in rows}
    series = []
    for i in range(months):
        month = add_months(start, i)
        row = found.get(month)
        total = row["expense"] - row["refund"] if row else ZERO
        series.append({"month": month, "label": month.strftime("%b %Y"), "total": total,
                       "income": row["income"] if row else ZERO})
    peak = max((max(m["total"], m["income"]) for m in series), default=ZERO)
    for item in series:
        item["height"] = max(round(item["total"] / peak * 100), 0) if peak else 0
        item["income_height"] = round(item["income"] / peak * 100) if peak else 0
        item["net"] = item["income"] - item["total"]
    return series


# --- accounts -------------------------------------------------------------------

def accounts_with_balances(user, include_archived=False):
    """opening balance + income + refunds - expenses - transfers out + transfers in."""
    accounts = list(Account.objects.filter(user=user))
    mine = Transaction.objects.filter(user=user)
    change = {}
    for row in mine.filter(account__isnull=False).values("account", "kind").annotate(total=Sum("amount")).order_by():
        sign = 1 if row["kind"] in (Transaction.INCOME, Transaction.REFUND) else -1
        change[row["account"]] = change.get(row["account"], ZERO) + sign * row["total"]
    for row in mine.filter(to_account__isnull=False).values("to_account").annotate(total=Sum("amount")).order_by():
        change[row["to_account"]] = change.get(row["to_account"], ZERO) + row["total"]
    for account in accounts:
        account.balance = account.opening_balance + change.get(account.pk, ZERO)
    return accounts if include_archived else [a for a in accounts if not a.archived]


# --- budgets --------------------------------------------------------------------

def period_bounds(period, today):
    if period == "weekly":
        start = week_start(today)
        return start, start + timedelta(days=7)
    return add_months(today, 0), add_months(today, 1)


def budget_status(user, today=None, names=None):
    today = today or timezone.localdate()
    budgets = list(Budget.objects.filter(user=user))
    if not budgets:
        return []
    names = names or category_names(user)
    spent_in = {}
    for period in {b.period for b in budgets}:
        start, end = period_bounds(period, today)
        spent_in[period] = spent_by_category(
            Transaction.objects.filter(user=user, date__gte=start, date__lt=end))
    result = []
    for budget in budgets:
        spent_map = spent_in[budget.period]
        spent = sum(spent_map.values(), ZERO) if budget.category == Budget.OVERALL \
            else spent_map.get(budget.category, ZERO)
        percent = max(round(spent / budget.amount * 100), 0)
        result.append({
            "id": budget.id,
            "category": budget.category,
            "period": budget.period,
            "period_name": budget.get_period_display(),
            "name": names.get(budget.category, "Other"),
            "limit": budget.amount,
            "alert_percent": budget.alert_percent,
            "spent": spent,
            "remaining": budget.amount - spent,
            "over_by": max(spent - budget.amount, ZERO),
            "percent": percent,
            "bar": min(percent, 100),
            "state": "over" if spent > budget.amount else "near" if percent >= budget.alert_percent else "ok",
        })
    return result


# --- bills ----------------------------------------------------------------------

def next_due_after(due, frequency, anchor_day):
    if frequency == "weekly":
        return due + timedelta(days=7)
    months = {"monthly": 1, "quarterly": 3, "yearly": 12}[frequency]
    first = add_months(due, months)
    return first.replace(day=min(anchor_day, calendar.monthrange(first.year, first.month)[1]))


def pay_bill(user, bill_id, due_date, account=None, paid_on=None, amount=None):
    """Record one payment of one due date. Paying the same due date twice is refused."""
    with db_transaction.atomic():
        # The row lock makes a double click or two open tabs wait for each other.
        bill = Bill.objects.select_for_update().filter(pk=bill_id, user=user).first()
        if bill is None:
            raise ActionError("That bill no longer exists.")
        if not bill.active or bill.next_due != due_date or bill.payments.filter(due_date=due_date).exists():
            raise ActionError(f"{bill.name} is already marked as paid for that date.")
        paid = Transaction.objects.create(
            user=user, kind=Transaction.EXPENSE, amount=amount or bill.amount, category=bill.category,
            description=bill.name, date=paid_on or timezone.localdate(), account=account,
            payment_method={"cash": "cash", "bank": "bank"}.get(getattr(account, "type", "cash"), "wallet"),
        )
        BillPayment.objects.create(bill=bill, due_date=due_date, transaction=paid)
        if bill.frequency == "once":
            bill.active = False
        else:
            done = set(bill.payments.values_list("due_date", flat=True))
            upcoming = next_due_after(due_date, bill.frequency, bill.anchor_day)
            while upcoming in done:
                upcoming = next_due_after(upcoming, bill.frequency, bill.anchor_day)
            bill.next_due = upcoming
        bill.save(update_fields=["next_due", "active"])
    return paid


def bills_due(user, today=None):
    """Active bills with a status: overdue, due soon (inside the reminder window) or later."""
    today = today or timezone.localdate()
    bills = list(Bill.objects.filter(user=user, active=True).select_related("account"))
    for bill in bills:
        bill.days = (bill.next_due - today).days
        bill.days_abs = abs(bill.days)
        bill.state = "overdue" if bill.days < 0 else "soon" if bill.days <= bill.reminder_days else "later"
    return bills


def unpaid_before(bills, end):
    """Total of every unpaid occurrence dated before `end`, including overdue ones."""
    total = ZERO
    for bill in bills:
        due = bill.next_due
        while due < end:
            total += bill.amount
            if bill.frequency == "once":
                break
            due = next_due_after(due, bill.frequency, bill.anchor_day)
    return total


# --- goals ----------------------------------------------------------------------

def goals_with_progress(user, today=None):
    today = today or timezone.localdate()
    goals = list(Goal.objects.filter(user=user).annotate(saved=Sum("contributions__amount", default=ZERO)))
    for goal in goals:
        goal.remaining = max(goal.target - goal.saved, ZERO)
        goal.percent = min(max(int(goal.saved / goal.target * 100), 0), 100)
        goal.monthly_needed = None
        goal.overdue = bool(goal.deadline and goal.deadline < today and goal.remaining)
        if goal.deadline and goal.remaining and not goal.overdue:
            # Calendar months left, counting this one.
            months = (goal.deadline.year - today.year) * 12 + goal.deadline.month - today.month + 1
            goal.monthly_needed = money(goal.remaining / months)
    return goals


def contribute(user, goal_id, amount, day, note="", submit_id=None):
    with db_transaction.atomic():
        goal = Goal.objects.select_for_update().filter(pk=goal_id, user=user).first()
        if goal is None:
            raise ActionError("That goal no longer exists.")
        if submit_id and goal.contributions.filter(submit_id=submit_id).exists():
            raise ActionError("That entry was already saved.")
        saved = goal.contributions.aggregate(total=Sum("amount", default=ZERO))["total"]
        if saved + amount < 0:
            raise ActionError(f"You can only take back up to Rs. {saved}.")
        return goal.contributions.create(amount=amount, date=day, note=note, submit_id=submit_id)


# --- dashboard and analytics ----------------------------------------------------

def overview(user, today=None):
    """Everything the dashboard and the summary API need, in a fixed number of queries."""
    today = today or timezone.localdate()
    mine = Transaction.objects.filter(user=user)
    month_start, next_month = add_months(today, 0), add_months(today, 1)
    previous_start = add_months(today, -1)
    this_month = Q(date__gte=month_start, date__lt=next_month)
    last_month = Q(date__gte=previous_start, date__lt=month_start)

    sums = mine.aggregate(
        all_expense=Sum("amount", filter=EXPENSE_Q, default=ZERO),
        all_refund=Sum("amount", filter=REFUND_Q, default=ZERO),
        count=Count("id", filter=EXPENSE_Q),
        everything=Count("id"),
        month_expense=Sum("amount", filter=this_month & EXPENSE_Q, default=ZERO),
        month_refund=Sum("amount", filter=this_month & REFUND_Q, default=ZERO),
        month_income=Sum("amount", filter=this_month & INCOME_Q, default=ZERO),
        previous_expense=Sum("amount", filter=last_month & EXPENSE_Q, default=ZERO),
        previous_refund=Sum("amount", filter=last_month & REFUND_Q, default=ZERO),
    )
    month_total = sums["month_expense"] - sums["month_refund"]
    previous_total = sums["previous_expense"] - sums["previous_refund"]

    names = category_names(user)
    month_rows = mine.filter(this_month)
    categories = category_totals(month_rows, names)
    daily = {r["date"].day: r["total"]
             for r in month_rows.filter(EXPENSE_Q).values("date").annotate(total=Sum("amount")).order_by()}
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    peak = max(daily.values(), default=ZERO)
    days = []
    for number in range(1, days_in_month + 1):
        amount = daily.get(number, ZERO)
        height = max(round(amount / peak * 100), 4) if amount else 0
        days.append({"number": number, "total": amount, "x": (number - 1) * 10, "y": 100 - height,
                     "height": height, "is_today": number == today.day})

    budgets = budget_status(user, today, names)
    overall = next((b for b in budgets if b["category"] == Budget.OVERALL and b["period"] == "monthly"), None)
    days_left = days_in_month - today.day + 1
    daily_allowance = money(max(overall["remaining"], ZERO) / days_left) if overall else None

    accounts = accounts_with_balances(user)
    balance = sum((a.balance for a in accounts), ZERO) if accounts else None
    bills = bills_due(user, today)
    bills_this_month = unpaid_before(bills, next_month)

    # Safe to spend per day: what is left after unpaid bills, limited by both
    # the monthly budget and the money actually in the accounts.
    limits = []
    if overall:
        limits.append(("budget", overall["remaining"] - bills_this_month))
    if balance is not None:
        limits.append(("balance", balance - bills_this_month))
    safe_daily = safe_basis = None
    if limits:
        safe_basis, available = min(limits, key=lambda pair: pair[1])
        safe_daily = money(max(available, ZERO) / days_left)

    change = None
    if previous_total > 0:
        change = round((month_total - previous_total) / previous_total * 100)

    recent = attach_category_names(list(mine.select_related("account", "to_account", "receipt")
                                        .defer("receipt__data")[:6]), names)
    return {
        "total": sums["all_expense"] - sums["all_refund"],
        "count": sums["count"],
        "has_transactions": sums["everything"] > 0,
        "month_total": month_total,
        "month_income": sums["month_income"],
        "previous_total": previous_total,
        "today": today,
        "days": days,
        "strip_width": days_in_month * 10,
        "days_left": days_left,
        "daily_average": money(month_total / today.day),
        "daily_allowance": daily_allowance,
        "safe_daily": safe_daily,
        "safe_basis": safe_basis,
        "balance": balance,
        "accounts": accounts,
        "bills": bills[:5],
        "bills_this_month": bills_this_month,
        "overall_budget": overall,
        "budgets": budgets,
        "alerts": [b for b in budgets if b["state"] != "ok"],
        "categories": categories,
        "change": change,
        "change_abs": abs(change) if change is not None else None,
        "monthly": monthly_totals(mine, 6, today),
        "goals": goals_with_progress(user, today)[:4],
        "recent": recent,
    }


WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]


def analytics(user, month, today=None):
    """One month compared with the month before, plus plain rule-based observations."""
    today = today or timezone.localdate()
    mine = Transaction.objects.filter(user=user)
    names = category_names(user)
    start, end = add_months(month, 0), add_months(month, 1)
    previous_start = add_months(month, -1)
    rows = mine.filter(date__gte=start, date__lt=end)
    previous = mine.filter(date__gte=previous_start, date__lt=start)
    totals, before = flow(rows), flow(previous)

    now_map, before_map = spent_by_category(rows), spent_by_category(previous)
    comparison = [
        {"name": names.get(key, "Other"), "now": now_map.get(key, ZERO), "before": before_map.get(key, ZERO),
         "difference": now_map.get(key, ZERO) - before_map.get(key, ZERO)}
        for key in set(now_map) | set(before_map)
    ]
    comparison.sort(key=lambda c: -c["now"])

    # Spending by day of the week over the 90 days ending with this month (or today).
    last_day = min(end - timedelta(days=1), today)
    weekday_rows = (mine.filter(EXPENSE_Q, date__gt=last_day - timedelta(days=90), date__lte=last_day)
                    .annotate(day=ExtractWeekDay("date")).values("day")
                    .annotate(total=Sum("amount"), count=Count("id")).order_by())
    by_day = {r["day"]: r for r in weekday_rows}
    peak = max((r["total"] for r in by_day.values()), default=ZERO)
    weekdays = []
    for index, name in enumerate(WEEKDAYS, start=1):
        total = by_day.get(index, {}).get("total", ZERO)
        weekdays.append({"name": name, "total": total, "height": round(total / peak * 100) if peak else 0})
    sample = sum(r["count"] for r in by_day.values())

    insights = []

    def add(level, text):
        insights.append({"level": level, "text": text})

    is_current = start == add_months(today, 0)
    if totals["income"] > 0:
        saved = totals["income"] - totals["spent"]
        if saved < 0:
            add("bad", f"You spent Rs. {-saved:,.2f} more than you earned this month. "
                       "Check the largest categories below for something to trim.")
        else:
            add("good", f"You kept {round(saved / totals['income'] * 100)}% of this month's income "
                        f"(Rs. {saved:,.2f}). Consider adding some of it to a savings goal.")
    elif totals["spent"] > 0:
        add("info", "No income is recorded for this month. Add it to see your savings rate.")

    # Compare like with like: for the current month, only the same number of days.
    compare = before["spent"]
    span = "the month before"
    if is_current:
        cutoff = min(previous_start + timedelta(days=today.day), start)
        compare = flow(mine.filter(date__gte=previous_start, date__lt=cutoff))["spent"]
        span = "the same days last month"
    if compare > 0:
        percent = round((totals["spent"] - compare) / compare * 100)
        if percent >= 10:
            add("warn", f"Spending is {percent}% higher than {span}.")
        elif percent <= -10:
            add("good", f"Spending is {-percent}% lower than {span}.")

    rises = [c for c in comparison if c["before"] > 0 and c["difference"] > 0]
    if rises:
        top = max(rises, key=lambda c: c["difference"])
        add("warn", f"{top['name']} rose the most: Rs. {top['difference']:,.2f} more than the month before.")
    if totals["spent"] > 0 and comparison and comparison[0]["now"] / totals["spent"] >= Decimal("0.4"):
        add("info", f"{comparison[0]['name']} is {round(comparison[0]['now'] / totals['spent'] * 100)}% "
                    "of your spending. A category budget would help you watch it.")
    if sample >= 10:
        busiest = max(weekdays, key=lambda d: d["total"])
        add("info", f"Over the last 90 days you spent the most on {busiest['name']}s.")
    if is_current:
        for b in budget_status(user, today, names):
            if b["state"] == "over":
                add("bad", f"{b['name']} is over its {b['period']} budget by Rs. {b['over_by']:,.2f}.")
            elif b["state"] == "near":
                add("warn", f"{b['name']} has used {b['percent']}% of its {b['period']} budget.")
        overdue = [b for b in bills_due(user, today) if b.state == "overdue"]
        if overdue:
            add("bad", f"{overdue[0].name} is overdue. Pay it, then mark it as paid." if len(overdue) == 1
                else f"{len(overdue)} bills are overdue. Pay them, then mark each as paid.")

    return {
        "totals": totals, "before": before, "net": totals["income"] - totals["spent"],
        "categories": category_totals(rows, names), "comparison": comparison,
        "weekdays": weekdays, "weekday_sample": sample, "insights": insights,
        "monthly": monthly_totals(mine, 6, min(end - timedelta(days=1), today)),
    }


# --- CSV ------------------------------------------------------------------------

def csv_safe(value):
    """Stop spreadsheet programs from running a cell as a formula."""
    text = str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def _csv(filename, header, rows):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}-{timezone.localdate()}.csv"'
    writer = csv.writer(response)
    writer.writerow(header)
    writer.writerows(rows)
    return response


def csv_response(queryset, names):
    """The original expense export; the columns are unchanged."""
    return _csv("expenses", ["Date", "Category", "Description", "Payment method", "Amount"], (
        [e.date, csv_safe(names.get(e.category, "Other")), csv_safe(e.description),
         e.get_payment_method_display(), e.amount]
        for e in queryset.iterator(chunk_size=500)))


def transactions_csv(queryset, names):
    return _csv("transactions", ["Date", "Type", "Category", "Description", "Account", "To account",
                                 "Payment method", "Amount", "Notes"], (
        [t.date, t.get_kind_display(), "" if t.kind == "transfer" else csv_safe(names.get(t.category, "Other")),
         csv_safe(t.description), csv_safe(t.account or ""), csv_safe(t.to_account or ""),
         "" if t.kind == "transfer" else t.get_payment_method_display(), t.amount, csv_safe(t.notes)]
        for t in queryset.select_related("account", "to_account").iterator(chunk_size=500)))
