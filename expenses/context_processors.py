import uuid

from django.conf import settings
from django.utils import timezone
from django.utils.functional import SimpleLazyObject

from .permissions import is_owner


def owner(request):
    if hasattr(request, "user") and is_owner(request.user):
        return {"owner_admin_url": "/" + settings.ADMIN_URL}
    return {}


def quick_add(request):
    """The Quick add dialog. Built only if a template actually shows it."""
    user = getattr(request, "user", None)
    if not (user and user.is_authenticated):
        return {}
    from .forms import TransactionForm

    return {"new_submit_id": uuid.uuid4, "quick_form": SimpleLazyObject(lambda: TransactionForm(
        user, auto_id="quick_%s", initial={"kind": "expense", "date": timezone.localdate()}))}
