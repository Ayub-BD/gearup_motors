from .models import Category, Order, Service, ServiceBooking, SiteSettings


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


def dash_counts(request):
    """Pending counts for the manager sidebar badges & notification banner."""
    try:
        return {'dash_pending': {
            'bookings': ServiceBooking.objects.filter(status='pending').count(),
            'orders': Order.objects.filter(status='pending').count()}}
    except Exception:
        return {'dash_pending': {'bookings': 0, 'orders': 0}}