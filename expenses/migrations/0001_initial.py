import django.core.validators
import django.db.models.deletion
import django.utils.timezone
from decimal import Decimal

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Expense",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("amount", models.DecimalField(decimal_places=2, max_digits=10, validators=[django.core.validators.MinValueValidator(Decimal("0.01"))])),
                ("category", models.CharField(choices=[("food", "Food"), ("transport", "Transport"), ("shopping", "Shopping"), ("bills", "Bills"), ("entertainment", "Entertainment"), ("education", "Education"), ("health", "Health"), ("other", "Other")], default="other", max_length=20)),
                ("description", models.CharField(max_length=200)),
                ("date", models.DateField(default=django.utils.timezone.localdate)),
                ("payment_method", models.CharField(choices=[("cash", "Cash"), ("card", "Card"), ("bank", "Bank"), ("wallet", "Digital Wallet")], default="cash", max_length=20)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="expenses", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "ordering": ["-date", "-id"],
            },
        ),
    ]
