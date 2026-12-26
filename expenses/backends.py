from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend


class EmailOrUsernameBackend(ModelBackend):
    """Let people sign in with either their username or their email."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        User = get_user_model()
        identifier = username or kwargs.get(User.USERNAME_FIELD)
        if identifier and "@" in identifier and not User.objects.filter(username=identifier).exists():
            match = User.objects.filter(email__iexact=identifier).only("username").first()
            if match:
                identifier = match.username
        return super().authenticate(request, username=identifier, password=password)
