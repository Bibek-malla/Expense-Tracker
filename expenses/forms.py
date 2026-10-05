"""forms.py - a ModelForm builds an HTML form + validation from the model."""
from django import forms

from .models import Expense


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
