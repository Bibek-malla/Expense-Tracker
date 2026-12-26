from django.db import migrations


class Migration(migrations.Migration):
    """Database-level guarantee that two accounts cannot share an email."""

    dependencies = [
        ("expenses", "0002_budgets_indexes_constraints"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunSQL(
            sql="CREATE UNIQUE INDEX auth_user_email_ci_unique ON auth_user (LOWER(email)) WHERE email <> ''",
            reverse_sql="DROP INDEX auth_user_email_ci_unique",
        ),
    ]
