from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .finance import budget_status
from .models import Budget, Expense, Income, SavingsGoal


class PlanningTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("sam", password="x")
        self.other = User.objects.create_user("bob", password="x")
        self.client.force_login(self.user)
        self.month = date(2026, 12, 1)

    def test_income_crud_and_validation(self):
        data = {"amount": "100", "source": "salary", "description": "Pay", "date": "2026-12-01", "payment_method": "bank"}
        self.client.post(reverse("income_add"), {**data, "amount": "-1"})
        self.assertFalse(Income.objects.exists())
        self.client.post(reverse("income_add"), data)
        item = Income.objects.get(user=self.user)
        self.assertContains(self.client.get(reverse("income_list")), "Pay")
        self.client.post(reverse("income_edit", args=[item.pk]), {**data, "amount": "200"})
        item.refresh_from_db()
        self.assertEqual(item.amount, Decimal("200"))
        self.client.post(reverse("income_delete", args=[item.pk]))
        self.assertFalse(Income.objects.exists())

    def test_budget_thresholds_and_duplicates(self):
        Budget.objects.create(user=self.user, month=self.month, amount=100)
        Expense.objects.create(user=self.other, amount=500, description="x", date=self.month)
        expense = Expense.objects.create(user=self.user, amount=Decimal("79.99"), description="x", date=self.month)
        for amount, status in [("79.99", "ok"), ("80", "near"), ("100", "near"), ("100.01", "over")]:
            expense.amount = Decimal(amount)
            expense.save()
            self.assertEqual(budget_status(self.user, self.month)[0].status, status)
        self.client.post(reverse("budget_add"), {"amount": "5", "month": "2026-12", "category": ""})
        self.assertEqual(Budget.objects.count(), 1)
        self.assertContains(self.client.get("/budget/?month=2026-12"), "Over by")
        self.assertEqual(self.client.get("/budget/?month=bad").status_code, 200)

    def test_goal_contributions(self):
        goal = SavingsGoal.objects.create(user=self.user, name="Bike", target_amount=100)
        url = reverse("goal_contribute", args=[goal.pk])
        for amount in ["40", "-50", "abc"]:
            self.client.post(url, {"amount": amount})
        goal.refresh_from_db()
        self.assertEqual((goal.saved_amount, goal.percent, goal.remaining), (40, 40, 60))
        self.assertContains(self.client.get("/"), "Bike")

    def test_other_users_records_are_hidden(self):
        records = {
            "income": Income.objects.create(user=self.other, amount=1, description="secret"),
            "budget": Budget.objects.create(user=self.other, amount=1, month=self.month),
            "goal": SavingsGoal.objects.create(user=self.other, name="secret", target_amount=1),
        }
        for slug, item in records.items():
            for action in ["edit", "delete"]:
                self.assertEqual(self.client.post(reverse(f"{slug}_{action}", args=[item.pk])).status_code, 404)
            self.assertNotContains(self.client.get(reverse(f"{slug}_list")), "secret")
        self.assertEqual(self.client.post(reverse("goal_contribute", args=[records["goal"].pk]), {"amount": 1}).status_code, 404)
