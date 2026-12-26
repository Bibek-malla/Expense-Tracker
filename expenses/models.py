from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone

POSITIVE = [MinValueValidator(Decimal("0.01"))]

EXPENSE_CATEGORIES = [
    ("food", "Food"),
    ("transport", "Transport"),
    ("shopping", "Shopping"),
    ("bills", "Bills"),
    ("entertainment", "Entertainment"),
    ("education", "Education"),
    ("health", "Health"),
    ("other", "Other"),
]
INCOME_CATEGORIES = [
    ("salary", "Salary"),
    ("business", "Business"),
    ("allowance", "Allowance"),
    ("interest", "Interest"),
    ("gift", "Gift"),
    ("other", "Other"),
]
PAYMENT_CHOICES = [
    ("cash", "Cash"),
    ("card", "Card"),
    ("bank", "Bank"),
    ("wallet", "Digital Wallet"),
]


def owned_by_user(model_name):
    # db_index=False: each model has a composite index or constraint starting with user.
    return models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name=model_name, db_index=False)


class Category(models.Model):
    """A category a user added. Transactions store it as the key "c<id>"."""

    KINDS = [("expense", "Spending"), ("income", "Income")]

    user = owned_by_user("categories")
    name = models.CharField(max_length=40)
    kind = models.CharField(max_length=10, choices=KINDS, default="expense")

    class Meta:
        ordering = ["kind", "name"]
        constraints = [
            models.UniqueConstraint(fields=["user", "kind", "name"], name="one_category_name_per_user"),
        ]

    @property
    def key(self):
        return f"c{self.pk}"

    def __str__(self):
        return self.name


class Account(models.Model):
    TYPES = [
        ("cash", "Cash"),
        ("bank", "Bank"),
        ("esewa", "eSewa"),
        ("khalti", "Khalti"),
        ("wallet", "Other wallet"),
    ]

    user = owned_by_user("accounts")
    name = models.CharField(max_length=60)
    type = models.CharField(max_length=10, choices=TYPES, default="cash")
    opening_balance = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["archived", "id"]
        constraints = [
            models.UniqueConstraint(fields=["user", "name"], name="one_account_name_per_user"),
        ]

    def __str__(self):
        return self.name


class Transaction(models.Model):
    """One movement of money. Lives in the original expenses table, so old rows are untouched."""

    EXPENSE, INCOME, REFUND, TRANSFER = "expense", "income", "refund", "transfer"
    KINDS = [(EXPENSE, "Expense"), (INCOME, "Income"), (REFUND, "Refund"), (TRANSFER, "Transfer")]
    PAYMENT_CHOICES = PAYMENT_CHOICES

    user = owned_by_user("transactions")
    kind = models.CharField(max_length=10, choices=KINDS, default=EXPENSE)
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=POSITIVE)
    # A built-in key or "c<id>"; checked by the forms and serializers. Blank for transfers.
    category = models.CharField(max_length=20, default="other", blank=True)
    description = models.CharField(max_length=200)
    date = models.DateField(default=timezone.localdate)
    payment_method = models.CharField(max_length=20, choices=PAYMENT_CHOICES, default="cash")
    # RESTRICT: an account with history cannot be deleted, but deleting a user still works.
    account = models.ForeignKey(Account, on_delete=models.RESTRICT, null=True, blank=True,
                                related_name="transactions")
    to_account = models.ForeignKey(Account, on_delete=models.RESTRICT, null=True, blank=True,
                                   related_name="transfers_in")
    notes = models.TextField(blank=True, max_length=1000)
    # Filled from a hidden form field, so one rendered form can only save once.
    submit_id = models.UUIDField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "expenses_expense"
        ordering = ["-date", "-id"]
        indexes = [
            models.Index(fields=["user", "-date", "-id"], name="expense_user_date_idx"),
            models.Index(fields=["user", "category", "date"], name="expense_user_cat_date_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="expense_amount_positive"),
            models.CheckConstraint(
                condition=(
                    Q(kind="transfer", account__isnull=False, to_account__isnull=False)
                    & ~Q(account=F("to_account"))
                ) | (~Q(kind="transfer") & Q(to_account__isnull=True)),
                name="transfer_has_two_accounts",
            ),
            models.UniqueConstraint(fields=["user", "submit_id"], name="one_save_per_form"),
        ]

    def __str__(self):
        return f"{self.description} - {self.amount}"


class ExpenseManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(kind=Transaction.EXPENSE)


class Expense(Transaction):
    """Only the spending rows. The original /api/v1/expenses/ endpoints use this."""

    objects = ExpenseManager()

    class Meta:
        proxy = True
        ordering = ["-date", "-id"]


class Receipt(models.Model):
    """Kept in the database because free hosting wipes the local disk on every deploy."""

    transaction = models.OneToOneField(Transaction, on_delete=models.CASCADE, related_name="receipt")
    filename = models.CharField(max_length=120)
    content_type = models.CharField(max_length=40)
    data = models.BinaryField()


class Budget(models.Model):
    """A weekly or monthly spending limit, for everything ("all") or for one category."""

    OVERALL = "all"
    PERIODS = [("monthly", "Monthly"), ("weekly", "Weekly")]

    user = owned_by_user("budgets")
    category = models.CharField(max_length=20, default=OVERALL)
    period = models.CharField(max_length=7, choices=PERIODS, default="monthly")
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=POSITIVE)
    alert_percent = models.PositiveSmallIntegerField(
        default=80, validators=[MinValueValidator(1), MaxValueValidator(100)])

    class Meta:
        ordering = ["period", "category"]
        constraints = [
            models.UniqueConstraint(fields=["user", "category", "period"], name="one_budget_per_category_period"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="budget_amount_positive"),
        ]

    def __str__(self):
        return f"{self.category} ({self.period}): {self.amount}"


class Bill(models.Model):
    FREQUENCIES = [
        ("once", "One time"),
        ("weekly", "Every week"),
        ("monthly", "Every month"),
        ("quarterly", "Every 3 months"),
        ("yearly", "Every year"),
    ]

    user = owned_by_user("bills")
    name = models.CharField(max_length=80)
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=POSITIVE)
    category = models.CharField(max_length=20, default="bills")
    account = models.ForeignKey(Account, on_delete=models.SET_NULL, null=True, blank=True)
    frequency = models.CharField(max_length=10, choices=FREQUENCIES, default="monthly")
    next_due = models.DateField()
    # Day of month to return to, so a bill due on the 31st does not drift to the 28th.
    anchor_day = models.PositiveSmallIntegerField(default=1)
    reminder_days = models.PositiveSmallIntegerField(default=3, validators=[MaxValueValidator(60)])
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["next_due", "id"]
        indexes = [models.Index(fields=["user", "active", "next_due"], name="bill_user_due_idx")]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="bill_amount_positive")]

    def __str__(self):
        return self.name


class BillPayment(models.Model):
    bill = models.ForeignKey(Bill, on_delete=models.CASCADE, related_name="payments", db_index=False)
    due_date = models.DateField()
    transaction = models.ForeignKey(Transaction, on_delete=models.CASCADE, related_name="bill_payments")
    paid_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-due_date"]
        constraints = [
            # The database itself refuses to pay the same due date twice.
            models.UniqueConstraint(fields=["bill", "due_date"], name="one_payment_per_due_date"),
        ]


@receiver(post_delete, sender=BillPayment)
def reopen_bill(sender, instance, **kwargs):
    """Deleting the payment's transaction makes that due date unpaid again."""
    Bill.objects.filter(pk=instance.bill_id, next_due__gt=instance.due_date).update(
        next_due=instance.due_date, active=True)


class Goal(models.Model):
    user = owned_by_user("goals")
    name = models.CharField(max_length=80)
    target = models.DecimalField(max_digits=12, decimal_places=2, validators=POSITIVE)
    deadline = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["deadline", "id"]
        indexes = [models.Index(fields=["user", "deadline"], name="goal_user_idx")]
        constraints = [models.CheckConstraint(condition=Q(target__gt=0), name="goal_target_positive")]

    def __str__(self):
        return self.name


class GoalContribution(models.Model):
    """Money set aside for a goal (negative = taken back). Does not move account balances."""

    goal = models.ForeignKey(Goal, on_delete=models.CASCADE, related_name="contributions")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    date = models.DateField(default=timezone.localdate)
    note = models.CharField(max_length=120, blank=True)
    submit_id = models.UUIDField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-date", "-id"]
        constraints = [models.CheckConstraint(condition=~Q(amount=0), name="contribution_not_zero"),
                       models.UniqueConstraint(fields=["goal", "submit_id"], name="one_contribution_per_form")]
