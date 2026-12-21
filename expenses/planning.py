"""Income, budget and savings goal pages. Every query is limited to the signed-in user."""
from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from .finance import budget_status, total
from .forms import BudgetForm, ContributionForm, GoalForm, IncomeForm
from .models import Budget, Income, SavingsGoal


class Owned(LoginRequiredMixin):
    def get_queryset(self):
        return self.model.objects.filter(user=self.request.user)


class IncomeList(Owned, ListView):
    model = Income
    paginate_by = 20
    template_name = "income_list.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(total=total(self.get_queryset()), **kwargs)


class BudgetList(Owned, ListView):
    model = Budget
    template_name = "budget_list.html"

    def get_context_data(self, **kwargs):
        try:
            month = datetime.strptime(self.request.GET.get("month", ""), "%Y-%m").date()
        except ValueError:
            month = timezone.localdate().replace(day=1)
        return super().get_context_data(month=month, budgets=budget_status(self.request.user, month), **kwargs)


class GoalList(Owned, ListView):
    model = SavingsGoal
    template_name = "goal_list.html"


@login_required
@require_POST
def contribute(request, pk):
    form = ContributionForm(request.POST)
    with transaction.atomic():  # lock the row so two contributions cannot overwrite each other
        goal = get_object_or_404(SavingsGoal.objects.select_for_update(), pk=pk, user=request.user)
        new = goal.saved_amount + form.cleaned_data["amount"] if form.is_valid() else None
        if new is not None and 0 <= new <= 99999999:
            goal.saved_amount = new
            goal.save(update_fields=["saved_amount"])
            messages.success(request, f"{goal.name} updated.")
        else:
            messages.error(request, "Enter a valid amount. A withdrawal cannot exceed what is saved.")
    return redirect("goal_list")


class Editor(Owned, SuccessMessageMixin):
    template_name = "expense_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        if not kwargs.get("instance"):
            kwargs["instance"] = self.model(user=self.request.user)
        return kwargs


def crud(slug, label, model, form):
    done = reverse_lazy(f"{slug}_list")
    common = {"model": model, "success_url": done}
    extra = {"cancel": done}
    add = type("Add", (Editor, CreateView), {**common, "form_class": form, "success_message": f"{label.capitalize()} added.",
               "extra_context": {**extra, "title": f"Add {label}", "submit": f"Add {label}"}})
    edit = type("Edit", (Editor, UpdateView), {**common, "form_class": form, "success_message": f"{label.capitalize()} updated.",
                "extra_context": {**extra, "title": f"Edit {label}", "submit": "Save changes"}})
    delete = type("Delete", (Owned, SuccessMessageMixin, DeleteView), {**common, "template_name": "confirm_delete.html",
                  "success_message": f"{label.capitalize()} deleted.", "extra_context": {**extra, "label": label}})
    return [path(f"{slug}/add/", add.as_view(), name=f"{slug}_add"),
            path(f"{slug}/<int:pk>/edit/", edit.as_view(), name=f"{slug}_edit"),
            path(f"{slug}/<int:pk>/delete/", delete.as_view(), name=f"{slug}_delete")]


urlpatterns = [
    path("income/", IncomeList.as_view(), name="income_list"),
    path("budget/", BudgetList.as_view(), name="budget_list"),
    path("goal/", GoalList.as_view(), name="goal_list"),
    path("goal/<int:pk>/contribute/", contribute, name="goal_contribute"),
    *crud("income", "income", Income, IncomeForm),
    *crud("budget", "budget", Budget, BudgetForm),
    *crud("goal", "goal", SavingsGoal, GoalForm),
]
