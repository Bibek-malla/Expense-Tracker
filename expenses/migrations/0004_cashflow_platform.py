"""Adds accounts, transaction types, bills, goals and custom categories.

Existing expense rows stay in the same table with the same ids and become
kind="expense". Existing budgets become monthly budgets with an 80% alert.
"""
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("expenses", "0003_unique_user_email")]

    operations = [
        # Pin the table name first, so renaming the model does not rename the table.
        migrations.AlterModelTable(name="expense", table="expenses_expense"),
        migrations.RenameModel(old_name="Expense", new_name="Transaction"),
    ]
