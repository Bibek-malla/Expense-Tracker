"""Run with: python manage.py test"""

from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import Expense


class PrivacyTests(TestCase):
    """Users must never see or change each other's expenses."""

    def setUp(self):
        self.alice = User.objects.create_user("alice", password="pass12345!")
        self.bob = User.objects.create_user("bob", password="pass12345!")
        self.bobs_expense = Expense.objects.create(
            user=self.bob,
            amount="10.00",
            description="Bob secret lunch",
            category="food",
        )

    def test_login_required(self):
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_list_shows_only_own_expenses(self):
        Expense.objects.create(user=self.alice, amount="5.00", description="Alice tea")
        self.client.login(username="alice", password="pass12345!")
        response = self.client.get(reverse("expense_list"))
        self.assertContains(response, "Alice tea")
        self.assertNotContains(response, "Bob secret lunch")

    def test_cannot_edit_another_users_expense(self):
        self.client.login(username="alice", password="pass12345!")
        response = self.client.get(reverse("expense_edit", args=[self.bobs_expense.pk]))
        self.assertEqual(response.status_code, 404)

    def test_cannot_delete_another_users_expense(self):
        self.client.login(username="alice", password="pass12345!")
        response = self.client.post(
            reverse("expense_delete", args=[self.bobs_expense.pk])
        )
        self.assertEqual(response.status_code, 404)
        self.assertTrue(Expense.objects.filter(pk=self.bobs_expense.pk).exists())


class ExpenseTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("sam", password="pass12345!")
        self.client.login(username="sam", password="pass12345!")

    def test_add_expense_belongs_to_logged_in_user(self):
        self.client.post(
            reverse("expense_add"),
            {
                "amount": "25.50",
                "category": "food",
                "description": "Momo",
                "date": "2026-10-04",
                "payment_method": "cash",
            },
        )
        expense = Expense.objects.get()
        self.assertEqual(expense.user, self.user)
        self.assertEqual(expense.amount, Decimal("25.50"))

    def test_dashboard_totals(self):
        Expense.objects.create(user=self.user, amount="10.00", description="a")
        Expense.objects.create(user=self.user, amount="15.00", description="b")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.context["total"], Decimal("25.00"))
        self.assertEqual(response.context["count"], 2)

    def test_filter_by_category_and_search(self):
        Expense.objects.create(
            user=self.user, amount="10", description="Bus ticket", category="transport"
        )
        Expense.objects.create(
            user=self.user, amount="20", description="Pizza", category="food"
        )
        response = self.client.get(
            reverse("expense_list"), {"category": "food", "q": "piz"}
        )
        self.assertContains(response, "Pizza")
        self.assertNotContains(response, "Bus ticket")

    def test_sort_highest_first(self):
        Expense.objects.create(user=self.user, amount="5", description="small")
        Expense.objects.create(user=self.user, amount="50", description="big")
        response = self.client.get(reverse("expense_list"), {"sort": "highest"})
        amounts = [e.amount for e in response.context["expenses"]]
        self.assertEqual(amounts, sorted(amounts, reverse=True))
