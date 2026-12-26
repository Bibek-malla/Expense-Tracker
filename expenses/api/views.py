from django.db import IntegrityError, transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import generics, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .. import services
from ..forms import ExpenseFilterForm
from ..models import Budget, Expense
from . import serializers
from .throttles import AuthAccountThrottle, AuthIPThrottle

FILTER_PARAMS = [
    OpenApiParameter(name, kind) for name, kind in [
        ("q", OpenApiTypes.STR), ("category", OpenApiTypes.STR), ("date_from", OpenApiTypes.DATE),
        ("date_to", OpenApiTypes.DATE), ("sort", OpenApiTypes.STR),
    ]
]


class RegisterView(generics.CreateAPIView):
    serializer_class = serializers.RegisterSerializer
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [AuthIPThrottle]


class LoginView(TokenObtainPairView):
    throttle_classes = [AuthIPThrottle, AuthAccountThrottle]


class RefreshView(TokenRefreshView):
    serializer_class = serializers.SafeTokenRefreshSerializer
    throttle_classes = [AuthIPThrottle]


class LogoutView(APIView):
    serializer_class = serializers.LogoutSerializer

    @extend_schema(request=serializers.LogoutSerializer, responses={204: None})
    def post(self, request):
        serializer = serializers.LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(generics.RetrieveAPIView):
    serializer_class = serializers.UserSerializer

    def get_object(self):
        return self.request.user


class PasswordChangeView(APIView):
    throttle_classes = [AuthIPThrottle]
    serializer_class = serializers.PasswordChangeSerializer

    @extend_schema(request=serializers.PasswordChangeSerializer, responses={204: None})
    def post(self, request):
        serializer = serializers.PasswordChangeSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        request.user.set_password(serializer.validated_data["password"])
        request.user.save(update_fields=["password"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class OwnedViewSet(viewsets.ModelViewSet):
    """Users only ever see their own rows; anyone else's id returns 404."""

    model = None

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):  # schema generation
            return self.model.objects.none()
        return self.model.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


@extend_schema_view(list=extend_schema(parameters=FILTER_PARAMS))
class ExpenseViewSet(OwnedViewSet):
    model = Expense
    serializer_class = serializers.ExpenseSerializer

    def filter_queryset(self, queryset):
        if self.action not in ("list", "export"):
            return queryset
        form = ExpenseFilterForm(self.request.user, self.request.query_params)
        if not form.is_valid():
            raise ValidationError(form.errors)
        return services.filter_expenses(queryset, form.cleaned_data)

    @extend_schema(parameters=FILTER_PARAMS, responses={(200, "text/csv"): OpenApiTypes.STR})
    @action(detail=False, pagination_class=None)
    def export(self, request):
        return services.csv_response(self.filter_queryset(self.get_queryset()),
                                     services.category_names(request.user))


class BudgetViewSet(OwnedViewSet):
    model = Budget
    serializer_class = serializers.BudgetSerializer

    def perform_create(self, serializer):
        try:
            with transaction.atomic():
                serializer.save(user=self.request.user)
        except IntegrityError:
            raise ValidationError({"category": "You already have a budget for this category."})


class SummaryView(APIView):
    @extend_schema(responses=serializers.SummarySerializer)
    def get(self, request):
        return Response(serializers.SummarySerializer(services.overview(request.user)).data)
