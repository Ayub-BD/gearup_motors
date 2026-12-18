import re

from django.shortcuts import redirect
from django.urls import NoReverseMatch

EXEMPT = [
    r'^/site-lock/$',
    r'^/manager/',
    r'^/admin/',
    r'^/static/',
    r'^/media/',
]


class SiteLockMiddleware:
    """When the manager locks the website, all public pages redirect to the
    lock screen until the special unlock code is entered. Staff (manager)
    keeps dashboard access while locked."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from store.models import SiteSettings
        cfg = SiteSettings.load()
        if getattr(cfg, 'site_locked', False) and not request.user.is_staff:
            if not any(re.match(p, request.path) for p in EXEMPT):
                try:
                    return redirect('site_lock')
                except NoReverseMatch:
                    pass
        return self.get_response(request)