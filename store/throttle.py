"""Simple per-IP rate limiting for public POST forms (no external packages)."""
import time
from functools import wraps

from django.contrib import messages
from django.core.cache import cache
from django.shortcuts import redirect


def rate_limit(limit=5, window=600, message=None, redirect_to=None):
    """Allow at most `limit` POSTs per `window` seconds per IP, per view."""
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if request.method == 'POST':
                ip = (request.META.get('HTTP_X_FORWARDED_FOR', '')
                      or request.META.get('REMOTE_ADDR', '')).split(',')[0].strip() or 'unknown'
                key = f'gum-rl-{view.__name__}-{ip}'
                now = time.monotonic()
                hits = [t for t in (cache.get(key) or []) if now - t < window]
                if len(hits) >= limit:
                    messages.error(request, message or
                                   'Too many submissions. Please wait a few minutes and try again.')
                    return redirect(redirect_to or request.path)
                hits.append(now)
                cache.set(key, hits, window)
            return view(request, *args, **kwargs)
        return wrapper
    return decorator