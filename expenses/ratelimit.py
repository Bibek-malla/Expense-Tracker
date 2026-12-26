"""A small fixed-window rate limiter for the HTML login and register forms.

(The API uses DRF's throttle classes.)
"""
import hashlib
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.shortcuts import render


def client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if settings.NUM_PROXIES and forwarded:
        hops = [hop.strip() for hop in forwarded.split(",")]
        return hops[-min(settings.NUM_PROXIES, len(hops))]
    return request.META.get("REMOTE_ADDR", "")


def over_limit(key, limit, window):
    key = "rl:" + hashlib.sha256(key.encode()).hexdigest()
    cache.add(key, 0, window)
    try:
        return cache.incr(key) > limit
    except ValueError:  # expired between add and incr
        cache.set(key, 1, window)
        return False


def rate_limit(scope, limit, window, field=None):
    """Limit POSTs per IP, or per IP + submitted form field when `field` is given."""

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if request.method == "POST":
                key = f"{scope}:{client_ip(request)}"
                if field:
                    key += ":" + request.POST.get(field, "").strip().lower()
                if over_limit(key, limit, window):
                    response = render(request, "429.html", {"minutes": window // 60}, status=429)
                    response["Retry-After"] = str(window)
                    return response
            return view(request, *args, **kwargs)

        return wrapper

    return decorator
