"""forms.py - a ModelForm builds an HTML form + validation from the model."""
from django import forms
from django.utils import timezone

from .models import Budget, Expense, Income, SavingsGoal


class ExpenseForm(forms.ModelForm):
    class Meta:
        model = Expense
        # Note: "user" is NOT here. We set it in the view so nobody can
        # create an expense for someone else.
        fields = ["amount", "category", "description", "date", "payment_method"]
        widgets = {
            "amount": forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "placeholder": "0.00"}),
            "description": forms.TextInput(attrs={"placeholder": "e.g. Lunch at campus canteen"}),
            # type="date" gives a calendar picker in the browser.
            "date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }


class IncomeForm(forms.ModelForm):
    class Meta:
        model = Income
        fields = ["amount", "source", "description", "date", "payment_method"]
        widgets = {"date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}


class BudgetForm(forms.ModelForm):
    month = forms.DateField(input_formats=["%Y-%m"], initial=timezone.localdate,
                            widget=forms.DateInput(attrs={"type": "month"}, format="%Y-%m"))
    category = forms.ChoiceField(required=False, choices=[("", "Overall")] + Expense.CATEGORY_CHOICES)

    class Meta:
        model = Budget
        fields = ["amount", "month", "category"]

    def clean(self):
        data = super().clean()
        if data.get("month"):
            same = Budget.objects.filter(user=self.instance.user, month=data["month"],
                                         category=data.get("category", ""))
            if same.exclude(pk=self.instance.pk).exists():
                raise forms.ValidationError("You already have this budget for that month. Edit it instead.")
        return data


class GoalForm(forms.ModelForm):
    class Meta:
        model = SavingsGoal
        fields = ["name", "target_amount", "saved_amount", "target_date"]
        widgets = {"target_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}


class ContributionForm(forms.Form):
    amount = forms.DecimalField(max_digits=10, decimal_places=2)
