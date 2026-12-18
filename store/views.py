import json
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction, IntegrityError
from django.db.models import Avg, Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from .forms import BookingForm, CheckoutForm, ContactForm
from .models import (Brand, Category, Customer, DailyRevenue, Offer, Order,
                     OrderItem, Product, Review, Service, ServiceBooking,
                     SiteSettings, Worker)
from .throttle import rate_limit

def _stats():
    return [
        {'value': Product.objects.count() or 250, 'suffix': '+', 'label': 'Parts & Accessories'},
        {'value': ServiceBooking.objects.filter(status='completed').count(), 'suffix': '+',
         'label': 'Services Completed'},
        {'value': Customer.objects.count(), 'suffix': '+', 'label': 'Happy Customers'},
        {'value': Worker.objects.filter(is_active=True).count() or 1, 'suffix': '',
         'label': 'Expert Mechanics'},
    ]


def home(request):
    featured = (Product.objects.filter(is_featured=True)
                .select_related('category', 'brand')[:8])
    if not featured:
        featured = Product.objects.select_related('category', 'brand')[:8]
    ctx = {
        'featured': featured,
        'services': Service.objects.filter(is_active=True)[:6],
        'workers': Worker.objects.filter(is_active=True),
        'reviews': Review.objects.filter(is_active=True)[:6],
        'offers': Offer.running()[:3],
        'stats': _stats(),
        'form': ContactForm(),
    }
    return render(request, 'home.html', ctx)


def shop(request):
    products = Product.objects.select_related('category', 'brand')
    categories = Category.objects.annotate(n=Count('products'))
    brands = Brand.objects.annotate(n=Count('products'))
    q = request.GET.get('q', '').strip()
    cat = request.GET.get('category', '')
    brand = request.GET.get('brand', '')
    stock_f = request.GET.get('stock', '')
    if q:
        products = products.filter(Q(name__icontains=q) | Q(description__icontains=q) |
                                   Q(brand__name__icontains=q))
    if cat:
        products = products.filter(category__slug=cat)
    if brand:
        products = products.filter(brand__slug=brand)
    if stock_f == 'in':
        products = products.filter(stock__gt=0)
    elif stock_f == 'out':
        products = products.filter(stock=0)
    paginator = Paginator(products, 12)
    page = paginator.get_page(request.GET.get('page'))
    params = request.GET.copy()
    if 'page' in params:
        params.pop('page')
    return render(request, 'shop.html', {
        'page_obj': page, 'categories': categories, 'brands': brands, 'q': q,
        'selected_cat': cat, 'selected_brand': brand, 'stock_f': stock_f,
        'querystring': params.urlencode()})


def product_detail(request, slug):
    from urllib.parse import quote
    from .whatsapp import normalize_phone
    product = get_object_or_404(Product.objects.select_related('category', 'brand'), slug=slug)
    related = Product.objects.filter(category=product.category).exclude(pk=product.pk)[:4]
    num = normalize_phone(SiteSettings.load().whatsapp_number)
    wa_ask = (f'https://wa.me/{num}?text=' +
              quote(f'Hello GEAR UP MOTORS! I am interested in "{product.name}". '
                    f'Please tell me the price and availability.'))
    return render(request, 'product_detail.html',
                  {'product': product, 'related': related, 'wa_ask': wa_ask})


def services_page(request):
    return render(request, 'services.html',
                  {'services': Service.objects.filter(is_active=True)})


def about(request):
    return render(request, 'about.html', {'stats': _stats()})


def reviews_page(request):
    reviews = Review.objects.filter(is_active=True)
    avg = reviews.aggregate(a=Avg('rating'))['a'] or 0
    return render(request, 'reviews.html', {'reviews': reviews, 'avg': round(avg, 1)})


def contact(request):
    """Contact is handled via WhatsApp on the client side — the form's JS
    opens wa.me with the message pre-filled. Nothing is stored or emailed."""
    form = ContactForm(request.POST or None)
    return render(request, 'contact.html', {'form': form})


@rate_limit(limit=5, window=600, redirect_to='book_service')
def book_service(request):
    today = timezone.localdate()
    active = today
    raw = request.POST.get('booking_date') if request.method == 'POST' else request.GET.get('date')
    if raw:
        parsed = parse_date(raw)
        if parsed and today <= parsed <= today + timedelta(days=6):
            active = parsed

    # Build the 7-day slot board (manager-controlled spot model)
    slot_days = []
    for i in range(7):
        d = today + timedelta(days=i)
        board = ServiceBooking.slot_board(d)
        slot_days.append({
            'date': d,
            'board': board,
            'total': len(board),
            'free': sum(1 for s in board if not s['full'] and not s['blocked'] and not s.get('past')),
        })

    # Per day: anything bookable? when is the next free slot? group by period.
    def _period(t):
        return 'Morning' if t.hour < 12 else ('Afternoon' if t.hour < 17 else 'Evening')

    for idx, day_info in enumerate(slot_days):
        day_info['any_left'] = any(
            not s['full'] and not s['blocked'] and not s.get('past') for s in day_info['board']
        )
        day_info['next_free'] = None
        for j in range(idx, len(slot_days)):
            later = slot_days[j]
            for s in later['board']:
                if not s['full'] and not s['blocked'] and not s.get('past'):
                    day_info['next_free'] = (f"{later['date'].strftime('%a, %d %b')} "
                                             f"at {s['time'].strftime('%I:%M %p')}")
                    break
            if day_info['next_free']:
                break
        groups = {'Morning': [], 'Afternoon': [], 'Evening': []}
        for s in day_info['board']:
            if not s['blocked'] and not s.get('past'):
                groups[_period(s['time'])].append(s)
        day_info['periods'] = [(name, slots) for name, slots in groups.items() if slots]

    initial = {}
    sid = request.GET.get('service')
    if sid and sid.isdigit():
        initial['service'] = int(sid)
    initial['booking_date'] = active
    if request.method == 'POST':
        form = BookingForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                booking = form.save()
            auth_bookings = list(request.session.get('authorized_bookings', []))
            auth_bookings.append(booking.booking_id)
            request.session['authorized_bookings'] = auth_bookings[-20:]
            return redirect(f'/booking/success/?bid={booking.booking_id}')
        messages.error(request, 'Please fix the highlighted fields and try again.')
    else:
        form = BookingForm(initial=initial)
    return render(request, 'book_service.html',
                  {'form': form, 'services': Service.objects.filter(is_active=True),
                   'slot_days': slot_days, 'active_date': active})


def booking_success(request):
    bid = request.GET.get('bid', '').strip()
    is_staff = request.user.is_authenticated and request.user.is_staff
    authorized = is_staff or (bid and bid in request.session.get('authorized_bookings', []))
    booking = ServiceBooking.objects.filter(booking_id=bid).first() if authorized else None
    return render(request, 'booking_success.html', {'booking': booking})


def checkout(request):
    return render(request, 'checkout.html', {'form': CheckoutForm()})


@rate_limit(limit=10, window=3600, redirect_to='checkout')
@require_POST
def place_order(request):
    raw = request.POST.get('items', '[]')
    try:
        items = json.loads(raw)
    except json.JSONDecodeError:
        items = []
    form = CheckoutForm(request.POST)
    if not isinstance(items, list) or not items or not all(isinstance(it, dict) for it in items):
        messages.error(request, 'Your cart is empty or invalid.')
        return render(request, 'checkout.html', {'form': form})
    if not form.is_valid():
        messages.error(request, 'Please fill in every field correctly.')
        return render(request, 'checkout.html', {'form': form})

    data = form.cleaned_data
    email = data['email'].strip().lower()
    try:
        with transaction.atomic():
            # ---- crash-proof customer lookup (NO get_or_create) ----
            customer = Customer.objects.filter(email__iexact=email).first()
            if customer is None:
                try:
                    customer = Customer.objects.create(
                        email=email, name=data['name'],
                        phone=data['phone'], address=data['address'])
                except IntegrityError:
                    customer = Customer.objects.filter(email__iexact=email).first()
                    if customer is None:
                        raise ValueError('Could not save the customer record. Please try again.')
            else:
                created_ok(customer, data)

            order = Order.objects.create(customer=customer, source='online',
                                         address=data['address'])
            total = Decimal('0')
            for it in items:
                try:
                    prod_id = int(it.get('id'))
                    qty = int(it.get('qty', 1))
                except (TypeError, ValueError):
                    raise ValueError('Invalid item in your cart. Please refresh and try again.')
                if qty < 1 or qty > 999:
                    raise ValueError('Quantity must be between 1 and 999.')
                product = Product.objects.select_for_update().filter(pk=prod_id).first()
                if not product:
                    raise ValueError('One of the products no longer exists.')
                if product.stock < qty:
                    raise ValueError(f'Only {product.stock} left in stock for "{product.name}".')
                product.stock -= qty
                product.save(update_fields=['stock'])
                # final_price = price minus the best running offer (price if none)
                final_price = product.final_price
                OrderItem.objects.create(order=order, product=product,
                                         product_name=product.name,
                                         price=final_price, quantity=qty)
                total += final_price * qty
            order.subtotal = order.total = total
            order.save(update_fields=['subtotal', 'total'])
    except ValueError as exc:
        messages.error(request, str(exc))
        return render(request, 'checkout.html', {'form': form})
    except (InvalidOperation, TypeError):
        messages.error(request, 'Something went wrong with your cart. Please try again.')
        return render(request, 'checkout.html', {'form': form})

    auth_orders = list(request.session.get('authorized_orders', []))
    auth_orders.append(order.order_id)
    request.session['authorized_orders'] = auth_orders[-20:]
    # Confirmation reaches the customer on WhatsApp when the manager confirms
    return redirect('order_success', order.order_id)


def created_ok(customer, data):
    """Fill missing customer contact details on repeat orders without overwriting existing records."""
    updated = []
    if not customer.name and data.get('name'):
        customer.name = data['name']
        updated.append('name')
    if not customer.phone and data.get('phone'):
        customer.phone = data['phone']
        updated.append('phone')
    if not customer.address and data.get('address'):
        customer.address = data['address']
        updated.append('address')
    if updated:
        customer.save(update_fields=updated)
    return True


def order_success(request, order_id):
    is_staff = request.user.is_authenticated and request.user.is_staff
    if not is_staff and order_id not in request.session.get('authorized_orders', []):
        raise Http404('Order not found.')
    order = get_object_or_404(Order.objects.prefetch_related('items'), order_id=order_id)
    return render(request, 'order_success.html', {'order': order})