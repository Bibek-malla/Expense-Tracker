from decimal import Decimal

from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User
from django.db import transaction as db_transaction
from django.utils import timezone

from . import services
from .models import Account, Bill, Budget, Category, Goal, Receipt, Transaction

RECEIPT_LIMIT = 2 * 1024 * 1024


def number_widget(**attrs):
    return forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal", "placeholder": "0.00", **attrs})


def date_widget():
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class RegisterForm(UserCreationForm):
    email = forms.EmailField(required=True)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ["username", "email"]

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email


class LoginForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "Username or email"


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["username", "email"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].required = True

    def clean_username(self):
        username = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=username).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("A user with that username already exists.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email


class UserForm(forms.ModelForm):
    """A form that only ever offers, and saves to, the signed-in user's own things."""

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.instance.user = user

    def account_queryset(self, current=None):
        accounts = Account.objects.filter(user=self.user)
        return accounts.filter(archived=False) | accounts.filter(pk=current)


class TransactionForm(UserForm):
    receipt = forms.FileField(required=False, label="Receipt (JPG, PNG, WebP or PDF, up to 2 MB)",
                              widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp,application/pdf"}))
    remove_receipt = forms.BooleanField(required=False, label="Remove the attached receipt")
    category = forms.ChoiceField(required=False)

    class Meta:
        model = Transaction
        fields = ["kind", "amount", "description", "category", "account", "to_account",
                  "date", "payment_method", "notes"]
        labels = {"kind": "Type", "amount": "Amount (Rs.)", "payment_method": "Paid with",
                  "account": "Account", "to_account": "To account"}
        widgets = {
            "kind": forms.RadioSelect,
            "amount": number_widget(min="0.01"),
            "description": forms.TextInput(attrs={"placeholder": "What was it for?"}),
            "date": date_widget(),
            "notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, user, *args, **kwargs):
        super().__init__(user, *args, **kwargs)
        for name in ("kind", "payment_method", "description", "account", "to_account"):
            self.fields[name].required = False
        self.fields["kind"].choices = Transaction.KINDS
        self.fields["category"].choices = [
            ("Spending", services.category_choices(user, "expense")),
            ("Income", [(f"income:{key}", name) for key, name in services.category_choices(user, "income")]),
        ]
        self.fields["account"].queryset = self.account_queryset(self.instance.account_id)
        self.fields["account"].empty_label = "No account"
        self.fields["to_account"].queryset = self.account_queryset(self.instance.to_account_id)
        self.fields["to_account"].empty_label = "Choose an account"
        if self.instance.pk and self.instance.kind == "income":
            self.initial["category"] = f"income:{self.instance.category}"
        elif not self.instance.pk and "account" not in self.initial:
            first = self.fields["account"].queryset.first()
            if first:
                self.initial["account"] = first.pk
        self.has_receipt = bool(self.instance.pk) and Receipt.objects.filter(transaction=self.instance).exists()
        if not self.has_receipt:
            del self.fields["remove_receipt"]

    def clean_receipt(self):
        upload = self.cleaned_data.get("receipt")
        if not upload:
            return None
        if upload.size > RECEIPT_LIMIT:
            raise forms.ValidationError("The file is larger than 2 MB.")
        data = upload.read()
        # Judge the file by its first bytes, not by its name or what the browser claims.
        if data.startswith(b"\xff\xd8\xff"):
            content_type, extension = "image/jpeg", "jpg"
        elif data.startswith(b"\x89PNG\r\n\x1a\n"):
            content_type, extension = "image/png", "png"
        elif data.startswith(b"%PDF-"):
            content_type, extension = "application/pdf", "pdf"
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            content_type, extension = "image/webp", "webp"
        else:
            raise forms.ValidationError("Attach a JPG, PNG, WebP or PDF file.")
        return {"data": data, "content_type": content_type, "filename": f"receipt.{extension}"}

    def clean(self):
        data = super().clean()
        kind = data.get("kind") or "expense"
        data["kind"] = kind
        data["payment_method"] = data.get("payment_method") or "cash"
        choice = data.get("category") or ""
        is_income_choice = choice.startswith("income:")
        if kind == "transfer":
            data["category"] = ""
            source, target = data.get("account"), data.get("to_account")
            if not source:
                self.add_error("account", "Choose the account the money comes from.")
            if not target:
                self.add_error("to_account", "Choose the account the money goes to.")
            elif source == target:
                self.add_error("to_account", "Choose two different accounts.")
            if not data.get("description") and target:
                data["description"] = f"Transfer to {target.name}"
        else:
            data["to_account"] = None
            key = choice.removeprefix("income:") or "other"
            if choice and is_income_choice != (kind == "income") and key != "other":
                self.add_error("category", "Choose a category that matches the type.")
            data["category"] = key
            if not data.get("description"):
                self.add_error("description", "This field is required.")
        return data

    def save(self, commit=True):
        with db_transaction.atomic():
            item = super().save()
            upload = self.cleaned_data.get("receipt")
            if upload:
                Receipt.objects.update_or_create(transaction=item, defaults=upload)
            elif self.cleaned_data.get("remove_receipt"):
                Receipt.objects.filter(transaction=item).delete()
        return item


class AccountForm(UserForm):
    class Meta:
        model = Account
        fields = ["name", "type", "opening_balance"]
        labels = {"opening_balance": "Opening balance (Rs.)"}
        widgets = {"name": forms.TextInput(attrs={"placeholder": "Nabil savings"}),
                   "opening_balance": number_widget()}

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if Account.objects.filter(user=self.user, name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("You already have an account with this name.")
        return name


class BudgetForm(UserForm):
    category = forms.ChoiceField(label="Limit for")

    class Meta:
        model = Budget
        fields = ["category", "period", "amount", "alert_percent"]
        labels = {"amount": "Limit (Rs.)", "alert_percent": "Warn me at (% used)"}
        widgets = {"amount": number_widget(min="0.01"),
                   "alert_percent": forms.NumberInput(attrs={"min": 1, "max": 100})}

    def __init__(self, user, *args, **kwargs):
        super().__init__(user, *args, **kwargs)
        self.fields["category"].choices = [(Budget.OVERALL, "All spending")] + \
            services.category_choices(user, "expense")
        self.fields["period"].required = self.fields["alert_percent"].required = False

    def clean_period(self):
        return self.cleaned_data["period"] or "monthly"

    def clean_alert_percent(self):
        value = self.cleaned_data["alert_percent"]
        return 80 if value is None else value

    def validate_constraints(self):
        pass  # saving an existing category and period replaces it


class BillForm(UserForm):
    category = forms.ChoiceField()

    class Meta:
        model = Bill
        fields = ["name", "amount", "frequency", "next_due", "category", "account", "reminder_days"]
        labels = {"amount": "Amount (Rs.)", "next_due": "Next due date", "frequency": "Repeats",
                  "account": "Usually paid from", "reminder_days": "Remind me this many days before"}
        widgets = {"name": forms.TextInput(attrs={"placeholder": "Rent, internet, subscription"}),
                   "amount": number_widget(min="0.01"), "next_due": date_widget()}

    def __init__(self, user, *args, **kwargs):
        super().__init__(user, *args, **kwargs)
        self.fields["category"].choices = services.category_choices(user, "expense")
        if not self.instance.pk:
            self.initial.setdefault("category", "bills")
        self.fields["account"].queryset = self.account_queryset(self.instance.account_id)
        self.fields["account"].empty_label = "No account"

    def save(self, commit=True):
        if "next_due" in self.changed_data or not self.instance.pk:
            self.instance.anchor_day = self.cleaned_data["next_due"].day
            self.instance.active = True
        return super().save(commit)

    def clean_next_due(self):
        due = self.cleaned_data["next_due"]
        if (self.instance.pk and "next_due" in self.changed_data
                and self.instance.payments.filter(due_date=due).exists()):
            raise forms.ValidationError("That date is already marked as paid.")
        return due


class PayBillForm(forms.Form):
    due_date = forms.DateField(widget=forms.HiddenInput)
    paid_on = forms.DateField(required=False, widget=date_widget())
    account = forms.ModelChoiceField(required=False, queryset=Account.objects.none(), empty_label="No account")

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = Account.objects.filter(user=user, archived=False)


class GoalForm(UserForm):
    class Meta:
        model = Goal
        fields = ["name", "target", "deadline"]
        labels = {"target": "Target amount (Rs.)", "deadline": "Deadline (optional)"}
        widgets = {"name": forms.TextInput(attrs={"placeholder": "New laptop"}),
                   "target": number_widget(min="0.01"), "deadline": date_widget()}


class ContributionForm(forms.Form):
    amount = forms.DecimalField(max_digits=12, decimal_places=2, label="Amount (Rs.)",
                                help_text="Use a negative number to take money back.",
                                widget=number_widget())
    date = forms.DateField(initial=timezone.localdate, widget=date_widget())
    note = forms.CharField(required=False, max_length=120, label="Note (optional)")

    def clean_amount(self):
        if self.cleaned_data["amount"] == Decimal("0"):
            raise forms.ValidationError("Enter an amount other than zero.")
        return self.cleaned_data["amount"]


class CategoryForm(UserForm):
    class Meta:
        model = Category
        fields = ["name", "kind"]
        labels = {"kind": "Used for"}

    def clean(self):
        data = super().clean()
        name, kind = (data.get("name") or "").strip(), data.get("kind")
        if name and kind:
            taken = [label.lower() for _, label in services.category_choices(self.user, kind)]
            if name.lower() in taken:
                self.add_error("name", "That category already exists.")
            data["name"] = name
        return data

    def validate_constraints(self):
        pass  # clean() reports the duplicate next to the field


class ExpenseFilterForm(forms.Form):
    """Validates the query string for both the web list and the API."""

    q = forms.CharField(required=False, max_length=100)
    category = forms.ChoiceField(required=False)
    date_from = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    date_to = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    sort = forms.ChoiceField(required=False, choices=[
        ("newest", "Newest first"), ("oldest", "Oldest first"),
        ("highest", "Highest amount"), ("lowest", "Lowest amount"),
    ])

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        income = services.category_choices(user, "income")
        spending = services.category_choices(user, "expense")
        known = {key for key, _ in spending}
        self.fields["category"].choices = [("", "All categories")] + spending + \
            [(key, name) for key, name in income if key not in known]


class TransactionFilterForm(ExpenseFilterForm):
    kind = forms.ChoiceField(required=False, choices=[("", "All types")] + Transaction.KINDS)
    account = forms.ChoiceField(required=False)

    def __init__(self, user, *args, **kwargs):
        super().__init__(user, *args, **kwargs)
        self.fields["account"].choices = [("", "All accounts")] + \
            [(str(a.pk), a.name) for a in Account.objects.filter(user=user)]
