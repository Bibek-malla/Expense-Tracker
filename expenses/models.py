"""models.py - describes our database tables as Python classes."""
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class Expense(models.Model):
    # Each choice is (value saved in the database, label shown to the user).
    CATEGORY_CHOICES = [
        ("food", "Food"),
        ("transport", "Transport"),
        ("shopping", "Shopping"),
        ("bills", "Bills"),
        ("entertainment", "Entertainment"),
        ("education", "Education"),
        ("health", "Health"),
        ("other", "Other"),
    ]
    PAYMENT_CHOICES = [
        ("cash", "Cash"),
        ("card", "Card"),
        ("bank", "Bank"),
        ("wallet", "Digital Wallet"),
    ]

    # ForeignKey = "this expense belongs to ONE user". Deleting a user
    # deletes their expenses (CASCADE). related_name lets us write
    # user.expenses.all().
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="expenses")

    # DecimalField is the right type for money (floats can be inexact).
    amount = models.DecimalField(
        max_digits=10, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default="other")
    description = models.CharField(max_length=200)
    date = models.DateField(default=timezone.localdate)  # defaults to today
    payment_method = models.CharField(max_length=20, choices=PAYMENT_CHOICES, default="cash")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-id"]  # newest first by default
        indexes = [models.Index(fields=["user", "date"])]

    def __str__(self):
        return f"{self.description} - {self.amount}"


POSITIVE = [MinValueValidator(Decimal("0.01"))]


def money(**kwargs):
    kwargs.setdefault("validators", POSITIVE)
    return models.DecimalField(max_digits=10, decimal_places=2, **kwargs)


class Income(models.Model):
    SOURCE_CHOICES = [("salary", "Salary"), ("freelance", "Freelance"),
                      ("business", "Business"), ("other", "Other")]
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="incomes")
    amount = money()
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default="salary")
    description = models.CharField(max_length=200)
    date = models.DateField(default=timezone.localdate)
    payment_method = models.CharField(max_length=20, choices=Expense.PAYMENT_CHOICES, default="bank")

    class Meta:
        ordering = ["-date", "-id"]
        indexes = [models.Index(fields=["user", "date"])]


class Budget(models.Model):
    """A spending limit for one month. A blank category means all spending."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="budgets")
    month = models.DateField()  # always the 1st of the month
    category = models.CharField(max_length=20, choices=Expense.CATEGORY_CHOICES, blank=True)
    amount = money()

    class Meta:
        ordering = ["-month", "category"]
        constraints = [models.UniqueConstraint(fields=["user", "month", "category"], name="one_budget_per_month")]


class SavingsGoal(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="goals")
    name = models.CharField(max_length=100)
    target_amount = money()
    saved_amount = money(default=Decimal("0"), validators=[MinValueValidator(Decimal("0"))])
    target_date = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["target_date", "id"]

    @property
    def remaining(self):
        return max(self.target_amount - self.saved_amount, Decimal("0"))

    @property
    def percent(self):  # rounds down, so 100% means the target is really met
        return int(self.saved_amount * 100 / self.target_amount)
