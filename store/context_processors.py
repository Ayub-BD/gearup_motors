from .models import Category, Service, SiteSettings


def site_data(request):
    try:
        return {
            'site': SiteSettings.load(),
            'footer_services': Service.objects.filter(is_active=True)[:5],
            'footer_categories': Category.objects.all()[:6],
        }
    except Exception:
        return {
            'site': SiteSettings.load(),
            'footer_services': [],
            'footer_categories': [],
        }