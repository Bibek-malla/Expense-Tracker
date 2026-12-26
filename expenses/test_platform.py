"""Accounts, transaction types, bills, goals, budgets, analytics and isolation."""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import (Account, Bill, BillPayment, Budget, Category, Expense, Goal, Receipt,
                     Transaction)

PASSWORD = "Str0ng-pass-phrase!"
D = Decimal


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.today = timezone.localdate()
        self.alice = User.objects.create_user("alice", "alice@example.com", PASSWORD)
        self.bob = User.objects.create_user("bob", "bob@example.com", PASSWORD)
        self.cash = Account.objects.create(user=self.alice, name="Cash", opening_balance=D("1000.00"))
        self.esewa = Account.objects.create(user=self.alice, name="eSewa", type="esewa")
        self.client.force_login(self.alice)

    def post_txn(self, **data):
        data = {"kind": "expense", "amount": "10.00", "description": "x", "category": "food",
                "date": self.today.isoformat(), "account": self.cash.pk, **data}
        return self.client.post(reverse("expense_add"), data)

    def balance(self, account):
        return next(a.balance for a in services.accounts_with_balances(account.user, True) if a.pk == account.pk)


class TransactionTests(Base):
    def test_balances_and_totals_by_type(self):
        self.post_txn(kind="income", amount="500.00", category="income:salary")
        self.post_txn(amount="200.10")
        self.post_txn(kind="refund", amount="0.05")
        self.post_txn(kind="transfer", amount="300.00", to_account=self.esewa.pk, category="")
        self.assertEqual(self.balance(self.cash), D("999.95"))
        self.assertEqual(self.balance(self.esewa), D("300.00"))
        data = services.overview(self.alice)
        self.assertEqual(data["balance"], D("1299.95"))
        self.assertEqual(data["month_income"], D("500.00"))
        self.assertEqual(data["month_total"], D("200.05"))  # the transfer is not spending

    def test_transfer_needs_two_different_own_accounts(self):
        theirs = Account.objects.create(user=self.bob, name="Bob bank")
        for target in (self.cash.pk, theirs.pk, ""):
            response = self.post_txn(kind="transfer", to_account=target, category="")
            self.assertEqual(response.status_code, 200)
        self.assertFalse(Transaction.objects.exists())
        with self.assertRaises(IntegrityError), transaction.atomic():
            Transaction.objects.create(user=self.alice, kind="transfer", amount=1, description="x",
                                       account=self.cash, to_account=self.cash)

    def test_cannot_use_another_users_account_or_records(self):
        theirs = Account.objects.create(user=self.bob, name="Bob bank")
        self.assertEqual(self.post_txn(account=theirs.pk).status_code, 200)
        row = Transaction.objects.create(user=self.bob, amount=1, description="secret", account=theirs)
        bill = Bill.objects.create(user=self.bob, name="Rent", amount=1, next_due=self.today)
        goal = Goal.objects.create(user=self.bob, name="Car", target=1)
        Receipt.objects.create(transaction=row, filename="r.png", content_type="image/png", data=b"x")
        for name, pk in [("account_detail", theirs.pk), ("expense_edit", row.pk), ("receipt", row.pk),
                         ("bill_edit", bill.pk), ("goal_detail", goal.pk)]:
            self.assertEqual(self.client.get(reverse(name, args=[pk])).status_code, 404, name)
        for name, pk in [("account_archive", theirs.pk), ("account_delete", theirs.pk),
                         ("bill_pay", bill.pk), ("bill_delete", bill.pk), ("goal_delete", goal.pk)]:
            self.assertEqual(self.client.post(reverse(name, args=[pk])).status_code, 404, name)
        self.assertEqual(self.client.get(reverse("expense_add") + f"?repeat={row.pk}").status_code, 404)
        self.assertNotContains(self.client.get(reverse("expense_list")), "secret")
        self.assertNotContains(self.client.get(reverse("transaction_export")), "secret")

    def test_account_with_history_cannot_be_deleted_but_user_can(self):
        self.post_txn()
        self.client.post(reverse("account_delete", args=[self.cash.pk]))
        self.assertTrue(Account.objects.filter(pk=self.cash.pk).exists())
        self.alice.delete()
        self.assertFalse(Account.objects.filter(pk=self.cash.pk).exists())

    def test_receipt_upload_checks_content(self):
        fake = SimpleUploadedFile("a.png", b"<script>alert(1)</script>", "image/png")
        self.assertEqual(self.post_txn(receipt=fake).status_code, 200)
        self.assertFalse(Transaction.objects.exists())
        real = SimpleUploadedFile("a.png", b"\x89PNG\r\n\x1a\nrest", "image/png")
        self.post_txn(receipt=real)
        response = self.client.get(reverse("receipt", args=[Transaction.objects.get().pk]))
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertEqual(response.content, b"\x89PNG\r\n\x1a\nrest")

    def test_original_expense_api_and_export_only_see_spending(self):
        self.post_txn(kind="income", category="income:salary", description="pay")
        self.post_txn(description="tea")
        self.assertEqual([e.description for e in Expense.objects.all()], ["tea"])
        self.assertNotContains(self.client.get(reverse("expense_export")), "pay")
        self.assertContains(self.client.get(reverse("transaction_export")), "pay")

    def test_filters_repeat_and_csv_injection(self):
        self.post_txn(description="=HYPERLINK(1)", notes="campus")
        response = self.client.get(reverse("expense_list"), {"q": "campus", "account": self.cash.pk})
        self.assertEqual(response.context["count"], 1)
        self.assertContains(self.client.get(reverse("transaction_export")), "'=HYPERLINK(1)")
        repeat = self.client.get(reverse("expense_add") + f"?repeat={Transaction.objects.get().pk}")
        self.assertEqual(repeat.context["form"].initial["description"], "=HYPERLINK(1)")

    def test_success_message_only_on_success(self):
        bad = self.post_txn(amount="-4")
        self.assertNotContains(bad, "Expense added.")
        self.assertContains(bad, "Nothing was saved")
        good = self.client.post(reverse("expense_add"), {"amount": "4", "description": "y", "date": self.today.isoformat(),
                                                    "next": "//evil.example"},
                                follow=True)
        self.assertContains(good, "Expense added.")
        self.assertEqual(good.redirect_chain[-1][0], reverse("expense_list"))


class DoubleSubmitTests(Base):
    def test_one_form_saves_once(self):
        token = "7b0c6f0e-2a53-4f43-9d0d-0d7a3c1f4b11"
        self.post_txn(submit_id=token)
        again = self.client.post(reverse("expense_add"), {
            "amount": "10.00", "description": "x", "date": self.today.isoformat(), "submit_id": token}, follow=True)
        self.assertContains(again, "already saved")
        self.assertEqual(Transaction.objects.count(), 1)
        goal = Goal.objects.create(user=self.alice, name="Trip", target=50)
        for _ in range(2):
            self.client.post(reverse("goal_detail", args=[goal.pk]), {
                "action": "contribute", "amount": "5", "date": self.today.isoformat(), "submit_id": token})
        self.assertEqual(goal.contributions.count(), 1)


class BillTests(Base):
    def setUp(self):
        super().setUp()
        self.bill = Bill.objects.create(user=self.alice, name="Rent", amount=D("400.00"),
                                        next_due=date(2026, 1, 31), anchor_day=31, account=self.cash)

    def pay(self, due):
        return self.client.post(reverse("bill_pay", args=[self.bill.pk]),
                                {"due_date": due.isoformat(), "account": self.cash.pk}, follow=True)

    def test_pay_once_only_and_keep_month_end(self):
        self.assertContains(self.pay(date(2026, 1, 31)), "marked as paid")
        self.assertContains(self.pay(date(2026, 1, 31)), "already marked as paid")
        self.assertEqual(Transaction.objects.count(), 1)
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.next_due, date(2026, 2, 28))
        self.pay(date(2026, 2, 28))
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.next_due, date(2026, 3, 31))
        self.assertEqual(self.balance(self.cash), D("200.00"))

    def test_deleting_the_payment_reopens_the_bill(self):
        self.pay(date(2026, 1, 31))
        self.pay(date(2026, 2, 28))
        first = BillPayment.objects.get(due_date=date(2026, 1, 31))
        self.client.post(reverse("expense_delete", args=[first.transaction_id]))
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.next_due, date(2026, 1, 31))
        self.pay(date(2026, 1, 31))  # skips February, which is still paid
        self.bill.refresh_from_db()
        self.assertEqual(self.bill.next_due, date(2026, 3, 31))

    def test_one_time_bill_finishes(self):
        Bill.objects.filter(pk=self.bill.pk).update(frequency="once")
        self.pay(date(2026, 1, 31))
        self.bill.refresh_from_db()
        self.assertFalse(self.bill.active)


class GoalAndBudgetTests(Base):
    def test_goal_progress_and_monthly_amount(self):
        goal = Goal.objects.create(user=self.alice, name="Laptop", target=D("900.00"), deadline=date(2026, 3, 31))
        services.contribute(self.alice, goal.pk, D("300.00"), date(2026, 1, 1))
        with self.assertRaises(services.ActionError):
            services.contribute(self.alice, goal.pk, D("-301.00"), date(2026, 1, 1))
        found = services.goals_with_progress(self.alice, today=date(2026, 1, 15))[0]
        self.assertEqual((found.percent, found.monthly_needed), (33, D("200.00")))

    def test_weekly_and_monthly_budgets_with_alerts(self):
        today = date(2026, 12, 23)  # Wednesday; the week began Sunday the 20th
        for day, amount in [(19, "50"), (20, "60"), (23, "25")]:
            Transaction.objects.create(user=self.alice, amount=D(amount), category="food",
                                       description="x", date=date(2026, 12, day))
        Budget.objects.create(user=self.alice, category="food", period="weekly", amount=100)
        Budget.objects.create(user=self.alice, category="food", period="monthly", amount=100, alert_percent=90)
        states = {b["period"]: (b["spent"], b["state"]) for b in services.budget_status(self.alice, today)}
        self.assertEqual(states["weekly"], (D("85"), "near"))
        self.assertEqual(states["monthly"], (D("135"), "over"))

    def test_safe_daily_takes_unpaid_bills_into_account(self):
        today = date(2026, 12, 22)  # ten days left, counting today
        Bill.objects.create(user=self.alice, name="Net", amount=100, next_due=date(2026, 12, 24),
                            frequency="weekly")  # due twice: 24th and 31st
        data = services.overview(self.alice, today)
        self.assertEqual((data["safe_basis"], data["safe_daily"]), ("balance", D("80.00")))
        Budget.objects.create(user=self.alice, category="all", amount=500)
        data = services.overview(self.alice, today)
        self.assertEqual((data["safe_basis"], data["safe_daily"]), ("budget", D("30.00")))

    def test_custom_category_and_removal(self):
        self.client.post(reverse("category_add"), {"name": "Pets", "kind": "expense"})
        pets = Category.objects.get()
        self.post_txn(category=pets.key)
        self.client.post(reverse("budgets"), {"category": pets.key, "amount": "50"})
        self.assertContains(self.client.get(reverse("expense_list")), "Pets")
        theirs = Category.objects.create(user=self.bob, name="Secret")
        self.assertEqual(self.post_txn(category=theirs.key).status_code, 200)
        self.client.post(reverse("category_delete", args=[pets.pk]))
        self.assertEqual(Transaction.objects.get().category, "other")
        self.assertFalse(Budget.objects.exists())


class PageTests(Base):
    def test_profile_update(self):
        taken = self.client.post(reverse("profile_update"), {"username": "BOB", "email": "alice@example.com"})
        self.assertContains(taken, "already exists")
        self.assertContains(taken, "Welcome", count=0)
        done = self.client.post(reverse("profile_update"), {"username": "alicia", "email": "a@x.com"}, follow=True)
        self.assertContains(done, "Profile updated.")

    def test_every_page_renders_and_queries_stay_flat(self):
        bill = Bill.objects.create(user=self.alice, name="Rent", amount=5, next_due=self.today)
        goal = Goal.objects.create(user=self.alice, name="Trip", target=50,
                                   deadline=self.today + timedelta(days=60))
        self.post_txn(kind="transfer", to_account=self.esewa.pk, category="")
        self.post_txn(kind="income", category="income:gift")
        urls = [reverse(n) for n in ("dashboard", "expense_list", "expense_add", "accounts", "budgets",
                                     "bills", "goals", "summary", "account")]
        urls += [reverse("account_detail", args=[self.cash.pk]), reverse("bill_edit", args=[bill.pk]),
                 reverse("goal_detail", args=[goal.pk])]

        def count(url):
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(url).status_code, 200, url)
            return len(ctx)

        before = [count(u) for u in urls]
        for _ in range(20):
            self.post_txn()
        self.assertEqual([count(u) for u in urls], before)

    def test_new_user_sees_setup_steps_not_empty_charts(self):
        self.client.force_login(self.bob)
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, "Set up CashFlow")
        self.assertNotContains(response, 'class="strip"')
