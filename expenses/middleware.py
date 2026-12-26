from django.conf import settings
from django.http import Http404
from django.views.defaults import page_not_found

from .permissions import is_owner

CSP = (
    "default-src 'self'; img-src 'self' data:; object-src 'none'; "
    "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)


class ContentSecurityPolicyMiddleware:
    """Only allow scripts, styles and fonts that this site serves itself."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        # Swagger UI (docs) and Django's debug pages need inline scripts.
        skip = request.path.startswith("/api/docs/") or (settings.DEBUG and response.status_code >= 400)
        if not skip:
            response.setdefault("Content-Security-Policy", CSP)
        return response


class OwnerOnlyAdminMiddleware:
    """The admin answers 404 to everyone but the owner, as if it did not exist.

    The owner signs in on the normal /login/ page first, then opens the admin URL.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info.rstrip("/") + "/"
        if path.startswith("/" + settings.ADMIN_URL) and not is_owner(request.user):
            return page_not_found(request, Http404())
        return self.get_response(request)
