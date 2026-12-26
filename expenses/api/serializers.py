from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework import serializers
from rest_framework_simplejwt.exceptions import AuthenticationFailed, TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.utils import get_md5_hash_password

from .. import services
from ..models import Budget, Expense


def check_password_rules(password, user):
    try:
        validate_password(password, user)
    except DjangoValidationError as error:
        raise serializers.ValidationError({"password": list(error.messages)})


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "email", "date_joined"]
        read_only_fields = fields


class RegisterSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(required=True)
    password = serializers.CharField(write_only=True, style={"input_type": "password"})

    class Meta:
        model = User
        fields = ["id", "username", "email", "password"]

    def validate_username(self, value):
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("A user with that username already exists.")
        return value

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return value.lower()

    def validate(self, attrs):
        check_password_rules(attrs["password"], User(username=attrs["username"], email=attrs["email"]))
        return attrs

    def create(self, validated_data):
        try:
            with transaction.atomic():
                return User.objects.create_user(**validated_data)
        except IntegrityError:  # two sign-ups at the same moment
            raise serializers.ValidationError({"detail": "That username or email is already taken."})


class PasswordChangeSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True)
    password = serializers.CharField(write_only=True)

    def validate_old_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Current password is incorrect.")
        return value

    def validate(self, attrs):
        check_password_rules(attrs["password"], self.context["request"].user)
        return attrs


class SafeTokenRefreshSerializer(TokenRefreshSerializer):
    """Also refuse refresh tokens issued before the last password change."""

    def validate(self, attrs):
        token = self.token_class(attrs["refresh"])
        user = User.objects.filter(pk=token.get(api_settings.USER_ID_CLAIM)).first()
        if not user or token.get(api_settings.REVOKE_TOKEN_CLAIM) != get_md5_hash_password(user.password):
            raise AuthenticationFailed("Token is no longer valid. Log in again.", code="token_revoked")
        return super().validate(attrs)


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()

    def save(self, user):
        try:
            token = RefreshToken(self.validated_data["refresh"])
        except TokenError:
            raise serializers.ValidationError({"refresh": "Token is invalid or expired."})
        if str(token.get("user_id")) != str(user.pk):
            raise serializers.ValidationError({"refresh": "Token does not belong to you."})
        token.blacklist()


def check_category(user, value, extra=()):
    allowed = [key for key, _ in services.category_choices(user, "expense")] + list(extra)
    if value not in allowed:
        raise serializers.ValidationError(f'"{value}" is not a valid choice.')
    return value


class ExpenseSerializer(serializers.ModelSerializer):
    category_label = serializers.SerializerMethodField()

    class Meta:
        model = Expense
        # No "user" field: it always comes from the token.
        fields = ["id", "amount", "category", "category_label", "description",
                  "date", "payment_method", "created_at"]
        read_only_fields = ["id", "created_at"]

    def get_category_label(self, obj) -> str:
        names = self.context.get("category_names")
        if names is None:  # looked up once per request, not once per row
            names = self.context["category_names"] = services.category_names(obj.user_id)
        return names.get(obj.category, "Other")

    def validate_category(self, value):
        return check_category(self.context["request"].user, value)


class BudgetSerializer(serializers.ModelSerializer):
    class Meta:
        model = Budget
        fields = ["id", "category", "period", "amount", "alert_percent"]

    def validate_category(self, value):
        return check_category(self.context["request"].user, value, [Budget.OVERALL])

    def validate(self, attrs):
        current = self.instance
        category = attrs.get("category", getattr(current, "category", Budget.OVERALL))
        period = attrs.get("period", getattr(current, "period", "monthly"))
        others = Budget.objects.filter(user=self.context["request"].user, category=category, period=period)
        if current:
            others = others.exclude(pk=current.pk)
        if others.exists():
            raise serializers.ValidationError({"category": "You already have a budget for this category."})
        return attrs


class CategoryTotalSerializer(serializers.Serializer):
    key = serializers.CharField()
    name = serializers.CharField()
    total = serializers.DecimalField(max_digits=14, decimal_places=2)
    percent = serializers.IntegerField()


class BudgetStatusSerializer(serializers.Serializer):
    category = serializers.CharField()
    period = serializers.CharField()
    limit = serializers.DecimalField(max_digits=14, decimal_places=2)
    spent = serializers.DecimalField(max_digits=14, decimal_places=2)
    remaining = serializers.DecimalField(max_digits=14, decimal_places=2)
    percent = serializers.IntegerField()
    state = serializers.CharField()


class MonthSerializer(serializers.Serializer):
    label = serializers.CharField()
    total = serializers.DecimalField(max_digits=14, decimal_places=2)


class SummarySerializer(serializers.Serializer):
    total = serializers.DecimalField(max_digits=14, decimal_places=2)
    count = serializers.IntegerField()
    month_total = serializers.DecimalField(max_digits=14, decimal_places=2)
    previous_total = serializers.DecimalField(max_digits=14, decimal_places=2)
    daily_average = serializers.DecimalField(max_digits=14, decimal_places=2)
    daily_allowance = serializers.DecimalField(max_digits=14, decimal_places=2, allow_null=True)
    safe_daily = serializers.DecimalField(max_digits=14, decimal_places=2, allow_null=True)
    month_income = serializers.DecimalField(max_digits=14, decimal_places=2)
    balance = serializers.DecimalField(max_digits=14, decimal_places=2, allow_null=True)
    categories = CategoryTotalSerializer(many=True)
    budgets = BudgetStatusSerializer(many=True)
    monthly = MonthSerializer(many=True)
