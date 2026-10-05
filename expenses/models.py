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

    def __str__(self):
        return f"{self.description} - {self.amount}"
