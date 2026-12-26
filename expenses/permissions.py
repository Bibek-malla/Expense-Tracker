from django.conf import settings


def is_owner(user):
    """True only for the single superuser named in ADMIN_OWNER_USERNAME."""
    return bool(
        settings.ADMIN_OWNER_USERNAME
        and user.is_authenticated
        and user.is_active
        and user.is_superuser
        and user.get_username() == settings.ADMIN_OWNER_USERNAME
    )
