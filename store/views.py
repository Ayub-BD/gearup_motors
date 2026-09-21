import json
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import BookingForm, CheckoutForm, ContactForm
from .models import (Category, Customer, DailyRevenue, Offer, Order, OrderItem,
                     Product, Review, Service, ServiceBooking, Worker)
from .utils import send_html_email
from django.db import transaction, IntegrityError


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
    featured = Product.objects.filter(is_featured=True).select_related('category')[:8]
    if not featured:
        featured = Product.objects.select_related('category')[:8]
    ctx = {
        'featured': featured,
        'services': Service.objects.filter(is_active=True)[:6],
        'workers': Worker.objects.filter(is_active=True)[:4],
        'reviews': Review.objects.filter(is_active=True)[:6],
        'offers': [o for o in Offer.objects.filter(is_active=True) if o.is_running][:3],
        'stats': _stats(),
    }
    return render(request, 'home.html', ctx)


def shop(request):
    products = Product.objects.select_related('category')
    categories = Category.objects.annotate(n=Count('products'))
    q = request.GET.get('q', '').strip()
    cat = request.GET.get('category', '')
    stock_f = request.GET.get('stock', '')
    if q:
        products = products.filter(Q(name__icontains=q) | Q(description__icontains=q))
    if cat:
        products = products.filter(category__slug=cat)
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
        'page_obj': page, 'categories': categories, 'q': q,
        'selected_cat': cat, 'stock_f': stock_f, 'querystring': params.urlencode(),
    })


def product_detail(request, slug):
    product = get_object_or_404(Product.objects.select_related('category'), slug=slug)
    related = Product.objects.filter(category=product.category).exclude(pk=product.pk)[:4]
    return render(request, 'product_detail.html', {'product': product, 'related': related})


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
    if request.method == 'POST':
        form = ContactForm(request.POST)
        if form.is_valid():
            send_html_email(
                f'Website contact — {form.cleaned_data["name"]}',
                request.site.email if hasattr(request, 'site') else 'hello@gearupmotors.com',
                'emails/contact_message.html', form.cleaned_data)
            messages.success(request, 'Message sent. We usually reply within one business day.')
            return redirect('contact')
        messages.error(request, 'Please check the form and try again.')
    else:
        form = ContactForm()
    return render(request, 'contact.html', {'form': form})


def book_service(request):
    initial = {}
    sid = request.GET.get('service')
    if sid and sid.isdigit():
        initial['service'] = int(sid)
    if request.method == 'POST':
        form = BookingForm(request.POST)
        if form.is_valid():
            booking = form.save()
            send_html_email('We received your booking — GEAR UP MOTORS', booking.email,
                            'emails/booking_received.html', {'booking': booking})
            return redirect(f'/booking/success/?bid={booking.booking_id}')
        messages.error(request, 'Please fix the highlighted fields and try again.')
    else:
        form = BookingForm(initial=initial)
    return render(request, 'book_service.html',
                  {'form': form, 'services': Service.objects.filter(is_active=True)})


def booking_success(request):
    bid = request.GET.get('bid', '')
    booking = ServiceBooking.objects.filter(booking_id=bid).first()
    return render(request, 'booking_success.html', {'booking': booking})


def checkout(request):
    return render(request, 'checkout.html', {'form': CheckoutForm()})


@require_POST
def place_order(request):
    raw = request.POST.get('items', '[]')
    try:
        items = json.loads(raw)
    except json.JSONDecodeError:
        items = []
    form = CheckoutForm(request.POST)
    if not items:
        messages.error(request, 'Your cart is empty.')
        return redirect('checkout')
    if not form.is_valid():
        messages.error(request, 'Please fill in every field correctly.')
        return redirect('checkout')

    data = form.cleaned_data
    try:
        with transaction.atomic():
            customer, _ = Customer.objects.get_or_create(
                email__iexact=data['email'],
                defaults={'name': data['name'], 'phone': data['phone'], 'address': data['address']})
            created_ok(customer, data)
            order = Order.objects.create(customer=customer, source='online',
                                         address=data['address'])
            total = Decimal('0')
            for it in items:
                try:
                    qty = max(1, int(it.get('qty', 1)))
                except (TypeError, ValueError):
                    qty = 1
                product = Product.objects.select_for_update().filter(pk=it.get('id')).first()
                if not product:
                    raise ValueError('One of the products no longer exists.')
                if product.stock < qty:
                    raise ValueError(f'Only {product.stock} left in stock for "{product.name}".')
                product.stock -= qty
                product.save(update_fields=['stock'])
                # final_price = price minus the best running offer (0% if none)
                final_price = product.final_price
                OrderItem.objects.create(order=order, product=product,
                                         product_name=product.name,
                                         price=final_price, quantity=qty)
                total += final_price * qty
            order.subtotal = order.total = total
            order.save(update_fields=['subtotal', 'total'])
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect('checkout')
    except (InvalidOperation, TypeError):
        messages.error(request, 'Something went wrong with your cart. Please try again.')
        return redirect('checkout')

    send_html_email(f'Order confirmed — {order.order_id}', customer.email,
                    'emails/order_placed.html', {'order': order})
    return redirect('order_success', order.order_id)


def created_ok(customer, data):
    """Keep customer contact details fresh on repeat orders."""
    customer.name = data['name']
    customer.phone = data['phone']
    customer.address = data['address']
    customer.save(update_fields=['name', 'phone', 'address'])
    return True


def order_success(request, order_id):
    order = get_object_or_404(Order.objects.prefetch_related('items'), order_id=order_id)
    return render(request, 'order_success.html', {'order': order})