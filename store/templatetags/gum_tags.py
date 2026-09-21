from django import template

register = template.Library()


@register.filter
def taka(value):
    """Format a number as Bangladeshi Taka: ৳32,500"""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return value
    if v == int(v):
        return f'৳{int(v):,}'
    return f'৳{v:,.2f}'


@register.filter
def star_list(value):
    """Return a 5-item list of 1/0 flags. 4.5 rounds UP to 5 stars."""
    try:
        full = int(float(value) + 0.5)
    except (TypeError, ValueError):
        full = 0
    full = max(0, min(5, full))
    return [1 if i < full else 0 for i in range(5)]


@register.simple_tag
def nav_active(url_name, current):
    return 'active' if url_name == current else ''