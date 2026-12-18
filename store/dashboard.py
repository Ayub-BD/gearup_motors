import json
import uuid
from datetime import timedelta, time as dt_time
from decimal import Decimal, InvalidOperation
from functools import wraps
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth import (login as auth_login, logout as auth_logout,
                                 update_session_auth_hash)
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.db import transaction, IntegrityError
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import Coalesce, TruncMonth
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import (BrandForm, CategoryForm, OfferForm, ProductForm, ReviewForm,
                    ServiceForm, SiteSettingsForm, SlotSettingsForm, WorkerForm)
from .models import (Attendance, Brand, Category, Customer, DailyRevenue, Offer,
                     Order, OrderItem, Product, Review, Service, ServiceBooking,
                     SiteSettings, SlotBlock, Worker)
from .whatsapp import (booking_message, normalize_phone, order_message,
                       phone_is_valid_bd, wa_link)


def manager_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated or not request.user.is_staff:
            messages.error(request, 'Manager access required. Please sign in.')
            return redirect('manager_login')
        return view(request, *args, **kwargs)
    return wrapper


def _safe_next(request, fallback, *args, **kwargs):
    """Redirect to `next` only if it is a safe local URL."""
    nxt = request.POST.get('next') or request.GET.get('next') or ''
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return redirect(nxt)
    return redirect(fallback, *args, **kwargs)


def axes_lockout(request, credentials, *args, **kwargs):
    """Friendly page when manager login is locked after too many failures."""
    return render(request, 'dashboard/login.html',
                  {'form': AuthenticationForm(), 'locked_out': True}, status=403)


# Statuses that trigger a WhatsApp message to the customer
WHATSAPP_ORDER_STATUSES = {'confirmed', 'ready', 'completed', 'cancelled'}
WHATSAPP_BOOKING_STATUSES = {'confirmed', 'rejected', 'rescheduled', 'completed', 'cancelled'}


def _wa_web_url(phone, message):
    """Direct WhatsApp Web link with the message pre-composed."""
    num = normalize_phone(phone)
    return (f'https://web.whatsapp.com/send?phone={num}'
            f'&text={quote(message)}&type=phone_number&app_absent=0')


# ---------------- Auth ----------------

def manager_login(request):
    if request.user.is_authenticated and request.user.is_staff:
        return redirect('dashboard')
    if request.method == 'POST':
        form = AuthenticationForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            if not user.is_staff:
                form.add_error(None, 'This account has no manager access.')
            else:
                auth_login(request, user)
                return _safe_next(request, 'dashboard')
    else:
        form = AuthenticationForm()
    return render(request, 'dashboard/login.html', {'form': form})


def manager_logout(request):
    if request.method == 'POST':
        auth_logout(request)
        return redirect('manager_login')
    return redirect('dashboard')


# ---------------- Charts helper ----------------

def _series(range_sel):
    today = timezone.localdate()
    day_names = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
    if range_sel == '7':
        dates = [today - timedelta(days=i) for i in range(6, -1, -1)]
        labels = [d.strftime('%d %b') for d in dates]
    elif range_sel == '30':
        dates = [today - timedelta(days=i) for i in range(29, -1, -1)]
        labels = [d.strftime('%d %b') for d in dates]
    elif range_sel == 'month':
        start = today.replace(day=1)
        dates = [start + timedelta(days=i) for i in range((today - start).days + 1)]
        labels = [d.strftime('%d %b') for d in dates]
    else:  # current week, Monday..Sunday
        monday = today - timedelta(days=today.weekday())
        dates = [monday + timedelta(days=i) for i in range(7)]
        labels = [day_names[d.weekday()] for d in dates]
    rows = {r.date: r for r in DailyRevenue.objects.filter(date__gte=dates[0], date__lte=dates[-1])}
    revenue = [float(rows[d].revenue) if d in rows else 0 for d in dates]
    orders = [rows[d].orders_count if d in rows else 0 for d in dates]
    return {'labels': labels, 'revenue': revenue, 'orders': orders,
            'total': sum(revenue), 'orders_total': sum(orders),
            'start': dates[0].strftime('%d %b %Y'), 'end': dates[-1].strftime('%d %b %Y')}


# ---------------- Dashboard home ----------------

@manager_required
def dashboard_home(request):
    today = timezone.localdate()
    range_sel = request.GET.get('range', 'week')
    if range_sel not in ('week', '7', '30', 'month'):
        range_sel = 'week'
    series = _series(range_sel)

    hour = timezone.localtime().hour
    greeting = 'Good Morning' if hour < 12 else 'Good Afternoon' if hour < 17 else 'Good Evening'

    low = Product.objects.filter(stock__lte=F('low_stock_threshold')).order_by('stock')[:8]
    cards = [
        {'label': "Today's Revenue", 'value': float(DailyRevenue.objects.filter(date=today)
                .values_list('revenue', flat=True).first() or 0), 'icon': 'bi-cash-stack',
         'note': 'Recorded from completed orders'},
        {'label': "Today's Orders", 'value': Order.objects.filter(created_at__date=today).count(),
         'icon': 'bi-bag-check', 'note': 'Online + offline'},
        {'label': "Today's Bookings",
         'value': ServiceBooking.objects.filter(created_at__date=today).count(),
         'icon': 'bi-calendar2-check', 'note': 'New service bookings'},
        {'label': "Today's Deliveries",
         'value': Order.objects.filter(status='completed', updated_at__date=today).count(),
         'icon': 'bi-truck', 'note': 'Orders completed today'},
        {'label': 'Total Customers', 'value': Customer.objects.count(), 'icon': 'bi-people',
         'note': 'All registered customers'},
        {'label': 'Total Products', 'value': Product.objects.count(), 'icon': 'bi-box-seam',
         'note': 'Across every category'},
        {'label': 'Pending Orders', 'value': Order.objects.filter(status='pending').count(),
         'icon': 'bi-hourglass-split', 'note': 'Waiting for confirmation'},
        {'label': 'Low Stock', 'value': Product.objects.filter(
            stock__lte=F('low_stock_threshold')).count(), 'icon': 'bi-exclamation-triangle',
         'note': 'Needs restocking soon'},
    ]
    return render(request, 'dashboard/dashboard.html', {
        'dash_title': 'Dashboard', 'greeting': greeting, 'cards': cards,
        'series': series, 'range_sel': range_sel, 'low_stock': low,
        'recent_orders': Order.objects.select_related('customer')[:6],
        'recent_bookings': ServiceBooking.objects.select_related('service')[:6],
        'pending_bookings': ServiceBooking.objects.filter(status='pending').count(),
    })


# ---------------- Orders ----------------

@manager_required
def m_orders(request):
    status = request.GET.get('status', '')
    q = request.GET.get('q', '').strip()
    orders = Order.objects.select_related('customer').prefetch_related('items')
    if status in dict(Order.STATUS):
        orders = orders.filter(status=status)
    if q:
        orders = orders.filter(Q(order_id__icontains=q) |
                               Q(customer__name__icontains=q) |
                               Q(customer__phone__icontains=q))
    return render(request, 'dashboard/orders.html', {
        'dash_title': 'Orders', 'orders': orders[:200], 'status': status, 'q': q,
        'statuses': Order.STATUS})


@manager_required
def m_order_detail(request, pk):
    order = get_object_or_404(Order.objects.select_related('customer'), pk=pk)
    return render(request, 'dashboard/order_detail.html', {
        'dash_title': f'Order {order.order_id}', 'order': order, 'statuses': Order.STATUS})


@manager_required
@require_POST
def m_order_status(request, pk):
    new = request.POST.get('status', '')
    if new not in dict(Order.STATUS):
        messages.error(request, 'Invalid status.')
        return redirect('m_order_detail', pk=pk)
    try:
        with transaction.atomic():
            order = get_object_or_404(
                Order.objects.select_for_update().select_related('customer'), pk=pk
            )
            old = order.status
            today = timezone.localdate()

            if old == 'cancelled' and new != 'cancelled' and order.stock_restored:
                for item in order.items.select_related('product'):
                    if item.product_id:
                        prod = Product.objects.select_for_update().get(pk=item.product_id)
                        if prod.stock < item.quantity:
                            raise ValueError(
                                f'Cannot reopen order: only {prod.stock} left in stock for "{prod.name}".'
                            )
                        prod.stock -= item.quantity
                        prod.save(update_fields=['stock'])
                order.stock_restored = False

            if new == 'completed' and not order.revenue_recorded:
                DailyRevenue.record(today, order.total, 1)
                order.revenue_recorded = True
            elif new == 'cancelled':
                if order.revenue_recorded:
                    revenue_day = timezone.localtime(order.updated_at).date()
                    DailyRevenue.remove(revenue_day, order.total, 1)
                    order.revenue_recorded = False
                if not order.stock_restored:
                    for item in order.items.select_related('product'):
                        if item.product_id:
                            prod = Product.objects.select_for_update().get(pk=item.product_id)
                            prod.stock += item.quantity
                            prod.save(update_fields=['stock'])
                    order.stock_restored = True

            order.status = new
            order.save()
    except ValueError as exc:
        messages.error(request, str(exc))
        return _safe_next(request, 'm_order_detail', pk=pk)

    messages.success(request, f'Order {order.order_id} marked as {order.get_status_display()}.')
    if new != old and new in WHATSAPP_ORDER_STATUSES:
        # Auto-open WhatsApp Web in the form's new tab — message pre-composed.
        return redirect(_wa_web_url(order.customer.phone, order_message(order)))
    return _safe_next(request, 'm_order_detail', pk=pk)


@manager_required
def m_order_whatsapp(request, pk):
    order = get_object_or_404(
        Order.objects.select_related('customer').prefetch_related('items'), pk=pk)
    phone = order.customer.phone
    if request.method == 'POST':
        new_phone = request.POST.get('phone', '').strip()
        if new_phone:
            order.customer.phone = new_phone
            order.customer.save(update_fields=['phone'])
            phone = new_phone
            messages.success(request, 'Customer phone number updated.')
    message = order_message(order)
    normalized = normalize_phone(phone)
    return render(request, 'dashboard/whatsapp.html', {
        'dash_title': 'Send WhatsApp',
        'title': f'Order {order.order_id}',
        'customer_name': order.customer.name,
        'phone': phone, 'normalized': normalized,
        'phone_valid': phone_is_valid_bd(normalized),
        'message': message, 'wa_url': wa_link(phone, message),
        'web_url': _wa_web_url(phone, message),
        'back_url': reverse('m_order_detail', args=[pk]),
        'back_label': 'Back to order'})


# ---------------- Offline POS + receipt ----------------

@manager_required
def m_offline_order(request):
    products = Product.objects.filter(stock__gt=0).order_by('name')
    if request.method == 'POST':
        try:
            items = json.loads(request.POST.get('items', '[]'))
        except json.JSONDecodeError:
            items = []
        name = request.POST.get('name', '').strip()
        phone = request.POST.get('phone', '').strip()
        email = request.POST.get('email', '').strip()
        if not isinstance(items, list) or not items or not all(isinstance(it, dict) for it in items):
            messages.error(request, 'Add at least one valid product.')
            return redirect('m_offline_order')
        if not name or not phone:
            messages.error(request, 'Customer name and phone are required.')
            return redirect('m_offline_order')
        try:
            with transaction.atomic():
                if email:
                    email_norm = email.lower()
                    customer = Customer.objects.filter(email__iexact=email_norm).first()
                    if customer is None:
                        try:
                            customer = Customer.objects.create(
                                email=email_norm, name=name, phone=phone,
                                address='In-store purchase')
                        except IntegrityError:
                            customer = Customer.objects.filter(email__iexact=email_norm).first()
                            if customer is None:
                                raise ValueError('Could not save the customer record.')
                else:
                    customer = Customer.objects.create(
                        name=name, phone=phone,
                        email=f'walkin-{uuid.uuid4().hex[:10]}@instore.local',
                        address='In-store purchase')
                order = Order.objects.create(customer=customer, source='offline',
                                             status='completed', address='In-store purchase')
                total = Decimal('0')
                for it in items:
                    try:
                        prod_id = int(it.get('id'))
                        qty = int(it.get('qty', 1))
                    except (TypeError, ValueError):
                        raise ValueError('Invalid product or quantity in cart.')
                    if qty < 1 or qty > 999:
                        raise ValueError('Quantity must be between 1 and 999.')
                    raw_price = it.get('price')
                    if raw_price in (None, ''):
                        raise ValueError('Every item must have a valid price.')
                    try:
                        price = Decimal(str(raw_price))
                    except (TypeError, ValueError, InvalidOperation):
                        raise ValueError('Invalid item price.')
                    if price < 0:
                        raise ValueError('Price cannot be negative.')
                    product = Product.objects.select_for_update().filter(pk=prod_id).first()
                    if not product:
                        raise ValueError('A selected product no longer exists.')
                    if product.stock < qty:
                        raise ValueError(f'Only {product.stock} in stock for {product.name}.')
                    product.stock -= qty
                    product.save(update_fields=['stock'])
                    OrderItem.objects.create(order=order, product=product,
                                             product_name=product.name,
                                             price=price, quantity=qty)
                    total += price * qty
                order.subtotal = order.total = total
                order.revenue_recorded = True
                order.save()
                DailyRevenue.record(timezone.localdate(), order.total, 1)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect('m_offline_order')
        messages.success(request, f'Offline order {order.order_id} created.')
        return redirect('m_receipt', order.order_id)
    return render(request, 'dashboard/offline_order.html', {
        'dash_title': 'Create Offline Order', 'products_list': products})


@manager_required
def m_receipt(request, order_id):
    order = get_object_or_404(Order.objects.select_related('customer').prefetch_related('items'),
                              order_id=order_id)
    message = order_message(order)
    return render(request, 'dashboard/receipt.html', {
        'order': order, 'site': SiteSettings.load(),
        'wa_url': wa_link(order.customer.phone, message),
        'web_url': _wa_web_url(order.customer.phone, message),
        'wa_message': message})


# ---------------- Products / Categories / Inventory ----------------

@manager_required
def m_products(request):
    products = Product.objects.select_related('category', 'brand')
    q = request.GET.get('q', '').strip()
    cat = request.GET.get('category', '')
    brand = request.GET.get('brand', '')
    if q:
        products = products.filter(Q(name__icontains=q) | Q(category__name__icontains=q) |
                                   Q(brand__name__icontains=q))
    if cat:
        products = products.filter(category__slug=cat)
    if brand:
        products = products.filter(brand__slug=brand)
    return render(request, 'dashboard/products.html', {
        'dash_title': 'Products', 'products': products[:300],
        'categories': Category.objects.all(), 'brands': Brand.objects.all(),
        'q': q, 'cat': cat, 'brand': brand})


@manager_required
def m_product_form(request, pk=None):
    instance = get_object_or_404(Product, pk=pk) if pk else None
    if request.method == 'POST':
        form = ProductForm(request.POST, request.FILES, instance=instance)
        if form.is_valid():
            form.save()
            messages.success(request, 'Product saved.')
            return redirect('m_products')
    else:
        form = ProductForm(instance=instance)
    return render(request, 'dashboard/dash_form.html', {
        'dash_title': 'Edit Product' if instance else 'Add Product',
        'form': form, 'cancel_url': 'm_products', 'is_edit': bool(instance),
        'preview_url': instance.image.url if instance and instance.image else None})


@manager_required
@require_POST
def m_product_delete(request, pk):
    get_object_or_404(Product, pk=pk).delete()
    messages.success(request, 'Product deleted.')
    return redirect('m_products')


@manager_required
@require_POST
def m_product_stock(request, pk):
    product = get_object_or_404(Product, pk=pk)
    try:
        product.stock = max(0, int(request.POST.get('stock', product.stock)))
    except (TypeError, ValueError):
        messages.error(request, 'Invalid stock value.')
        return redirect('m_inventory')
    product.save(update_fields=['stock'])
    messages.success(request, f'Stock updated for {product.name}.')
    return _safe_next(request, 'm_inventory')


@manager_required
def m_categories(request):
    if request.method == 'POST':
        form = CategoryForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            messages.success(request, 'Category added.')
            return redirect('m_categories')
    else:
        form = CategoryForm()
    categories = Category.objects.annotate(n=Count('products'))
    return render(request, 'dashboard/categories.html', {
        'dash_title': 'Categories', 'form': form, 'categories': categories})


@manager_required
def m_category_form(request, pk):
    instance = get_object_or_404(Category, pk=pk)
    if request.method == 'POST':
        form = CategoryForm(request.POST, request.FILES, instance=instance)
        if form.is_valid():
            form.save()
            messages.success(request, 'Category updated.')
            return redirect('m_categories')
    else:
        form = CategoryForm(instance=instance)
    return render(request, 'dashboard/dash_form.html', {
        'dash_title': 'Edit Category', 'form': form, 'cancel_url': 'm_categories',
        'is_edit': True, 'preview_url': instance.image.url if instance.image else None})


@manager_required
@require_POST
def m_category_delete(request, pk):
    get_object_or_404(Category, pk=pk).delete()
    messages.success(request, 'Category deleted.')
    return redirect('m_categories')

# ---------------- Brands ----------------

@manager_required
def m_brands(request):
    if request.method == 'POST':
        form = BrandForm(request.POST, request.FILES)
        if form.is_valid():
            form.save()
            messages.success(request, 'Brand added.')
            return redirect('m_brands')
    else:
        form = BrandForm()
    brands = Brand.objects.annotate(n=Count('products'))
    return render(request, 'dashboard/brands.html', {
        'dash_title': 'Brands', 'form': form, 'brands': brands})


@manager_required
def m_brand_form(request, pk):
    instance = get_object_or_404(Brand, pk=pk)
    if request.method == 'POST':
        form = BrandForm(request.POST, request.FILES, instance=instance)
        if form.is_valid():
            form.save()
            messages.success(request, 'Brand updated.')
            return redirect('m_brands')
    else:
        form = BrandForm(instance=instance)
    return render(request, 'dashboard/dash_form.html', {
        'dash_title': 'Edit Brand', 'form': form, 'cancel_url': 'm_brands',
        'is_edit': True, 'preview_url': instance.logo.url if instance.logo else None})


@manager_required
@require_POST
def m_brand_delete(request, pk):
    get_object_or_404(Brand, pk=pk).delete()
    messages.success(request, 'Brand deleted — its products remain, assign them a new brand.')
    return redirect('m_brands')

@manager_required
def m_inventory(request):
    products = Product.objects.select_related('category').order_by('stock')
    f = request.GET.get('f', '')
    if f == 'in':
        products = products.filter(stock__gt=F('low_stock_threshold'))
    elif f == 'low':
        products = products.filter(stock__gt=0, stock__lte=F('low_stock_threshold'))
    elif f == 'out':
        products = products.filter(stock=0)
    counts = {'in': Product.objects.filter(stock__gt=F('low_stock_threshold')).count(),
              'low': Product.objects.filter(stock__gt=0,
                                            stock__lte=F('low_stock_threshold')).count(),
              'out': Product.objects.filter(stock=0).count()}

    # ---- Inventory value for the WHOLE catalog (ignores the tab filter) ----
    value_agg = Product.objects.aggregate(
        units=Coalesce(Sum('stock'), 0),
        value=Coalesce(Sum(ExpressionWrapper(F('price') * F('stock'),
                                             output_field=DecimalField(max_digits=14,
                                                                       decimal_places=2))),
                       Decimal('0')))
    # Sale value uses final_price (running offers applied) — computed here because
    # the offer logic lives on the model. Running offers are fetched once.
    running = list(Offer.running().prefetch_related('categories'))
    sale = Decimal('0')
    for p in Product.objects.only('price', 'stock', 'category_id'):
        best = max((o for o in running if o.applies_to(p)),
                   key=lambda o: o.discount_percent, default=None)
        price = p.price
        if best:
            price = (p.price * Decimal(100 - best.discount_percent)
                     / Decimal(100)).quantize(Decimal('0.01'))
        sale += price * p.stock

    totals = {'products': Product.objects.count(),
              'units': value_agg['units'] or 0,
              'value': value_agg['value'] or 0,
              'sale': sale}
    return render(request, 'dashboard/inventory.html', {
        'dash_title': 'Inventory', 'products': products[:300], 'f': f,
        'counts': counts, 'totals': totals})


# ---------------- Services ----------------

@manager_required
def m_services(request):
    return render(request, 'dashboard/services.html', {
        'dash_title': 'Services',
        'services': Service.objects.annotate(booking_count=Count('bookings'))})


@manager_required
def m_service_form(request, pk=None):
    instance = get_object_or_404(Service, pk=pk) if pk else None
    if request.method == 'POST':
        form = ServiceForm(request.POST, request.FILES, instance=instance)
        if form.is_valid():
            form.save()
            messages.success(request, 'Service saved.')
            return redirect('m_services')
    else:
        form = ServiceForm(instance=instance)
    return render(request, 'dashboard/dash_form.html', {
        'dash_title': 'Edit Service' if instance else 'Add Service',
        'form': form, 'cancel_url': 'm_services', 'is_edit': bool(instance),
        'preview_url': instance.image.url if instance and instance.image else None})


@manager_required
@require_POST
def m_service_delete(request, pk):
    get_object_or_404(Service, pk=pk).delete()
    messages.success(request, 'Service deleted.')
    return redirect('m_services')


@manager_required
@require_POST
def m_service_toggle(request, pk):
    service = get_object_or_404(Service, pk=pk)
    service.is_active = not service.is_active
    service.save(update_fields=['is_active'])
    messages.success(request,
                     f'{service.name} is now {"live" if service.is_active else "hidden"}.')
    return redirect('m_services')


# ---------------- Bookings ----------------

@manager_required
def m_bookings(request):
    bookings = (ServiceBooking.objects.select_related('service')
                .prefetch_related('assigned_workers'))
    status = request.GET.get('status', '')
    q = request.GET.get('q', '').strip()
    if status in dict(ServiceBooking.STATUS):
        bookings = bookings.filter(status=status)
    if q:
        bookings = bookings.filter(Q(booking_id__icontains=q) | Q(name__icontains=q) |
                                   Q(phone__icontains=q) | Q(bike_brand__icontains=q))

    # Workers currently on an active job (pending/confirmed/in_progress/ready)
    busy_ids = set(Worker.objects.filter(
        jobs__status__in=('pending', 'confirmed', 'in_progress', 'ready'))
        .values_list('pk', flat=True))

    return render(request, 'dashboard/bookings.html', {
        'dash_title': 'Bookings', 'bookings': bookings[:300],
        'status': status, 'q': q, 'statuses': ServiceBooking.STATUS,
        'workers': Worker.objects.filter(is_active=True),
        'busy_ids': busy_ids})

@manager_required
@require_POST
def m_booking_status(request, pk):
    booking = get_object_or_404(ServiceBooking, pk=pk)
    new = request.POST.get('status', '')
    if new not in dict(ServiceBooking.STATUS):
        messages.error(request, 'Invalid status.')
        return redirect('m_bookings')
    old = booking.status
    booking.status = new
    booking.save()
    messages.success(request,
                     f'Booking {booking.booking_id} → {booking.get_status_display()}.')
    if new != old and new in WHATSAPP_BOOKING_STATUSES:
        # Auto-open WhatsApp Web in the form's new tab — message pre-composed.
        return redirect(_wa_web_url(booking.phone, booking_message(booking)))
    return redirect('m_bookings')


@manager_required
def m_booking_whatsapp(request, pk):
    booking = get_object_or_404(ServiceBooking, pk=pk)
    phone = booking.phone
    if request.method == 'POST':
        new_phone = request.POST.get('phone', '').strip()
        if new_phone:
            booking.phone = new_phone
            booking.save(update_fields=['phone'])
            phone = new_phone
            messages.success(request, 'Booking phone number updated.')
    message = booking_message(booking)
    normalized = normalize_phone(phone)
    return render(request, 'dashboard/whatsapp.html', {
        'dash_title': 'Send WhatsApp',
        'title': f'Booking {booking.booking_id}',
        'customer_name': booking.name,
        'phone': phone, 'normalized': normalized,
        'phone_valid': phone_is_valid_bd(normalized),
        'message': message, 'wa_url': wa_link(phone, message),
        'web_url': _wa_web_url(phone, message),
        'back_url': reverse('m_bookings'),
        'back_label': 'Back to bookings'})


# ---------------- Slot Management ----------------

@manager_required
def m_slots(request):
    site = SiteSettings.load()
    # First-run safety: a 00:00 closing time means "never configured" —
    # seed sane defaults so the booking page never shows everything Closed.
    if not site.close_time or site.close_time == dt_time(0, 0):
        site.open_time = dt_time(9, 0)
        site.close_time = dt_time(18, 0)
        site.save(update_fields=['open_time', 'close_time'])
    if request.method == 'POST':
        form = SlotSettingsForm(request.POST, instance=site)
        if form.is_valid():
            form.save()
            messages.success(request, 'Saved — the booking page updates instantly.')
            return redirect('m_slots')
    else:
        form = SlotSettingsForm(instance=site)

    closed_set = [d.strip() for d in site.closed_days.split(',') if d.strip()]
    day_names = {0: 'Monday', 1: 'Tuesday', 2: 'Wednesday', 3: 'Thursday',
                 4: 'Friday', 5: 'Saturday', 6: 'Sunday'}
    closed_names = [day_names[int(d)] for d in closed_set
                    if d.isdigit() and int(d) in day_names]
    duration_label = {30: '30 min', 45: '45 min', 60: '1 hour', 90: '90 min',
                      120: '2 hours', 180: '3 hours'}.get(
        site.service_duration_minutes, f'{site.service_duration_minutes} min')

    # ---- Today's schedule, grouped Morning / Afternoon / Evening ----
    today = timezone.localdate()
    today_board = ServiceBooking.slot_board(today)
    todays_bookings = (ServiceBooking.objects.filter(booking_date=today)
                       .exclude(status__in=('cancelled', 'rejected'))
                       .select_related('service').order_by('booking_time'))
    by_time = {}
    for b in todays_bookings:
        by_time.setdefault(b.booking_time, []).append(b)

    def period_of(t):
        return 'Morning' if t.hour < 12 else ('Afternoon' if t.hour < 17 else 'Evening')

    periods = []
    for pname in ('Morning', 'Afternoon', 'Evening'):
        slots = []
        for s in today_board:
            if period_of(s['time']) == pname:
                slots.append({'time': s['time'], 'left': s['left'], 'full': s['full'],
                              'blocked': s['blocked'],
                              'bookings': by_time.get(s['time'], [])})
        periods.append({'name': pname, 'slots': slots})

    # ---- Week strip ----
    week = []
    for i in range(7):
        d = today + timedelta(days=i)
        board = ServiceBooking.slot_board(d)
        booked = (ServiceBooking.objects.filter(booking_date=d)
                  .exclude(status__in=('cancelled', 'rejected', 'completed')).count())
        week.append({'date': d, 'is_today': i == 0, 'closed': not board,
                     'booked': booked})

    upcoming = (ServiceBooking.objects
                .filter(booking_date__gt=today)
                .exclude(status__in=('cancelled', 'rejected'))
                .select_related('service').order_by('booking_date', 'booking_time')[:8])

    return render(request, 'dashboard/slots.html', {
        'dash_title': 'Slot Management', 'form': form, 'site': site,
        'tables': site.total_tables, 'duration_label': duration_label,
        'closed_names': closed_names, 'periods': periods,
        'today_board': today_board,          # ← THE FIX (was missing)
        'today_bookings': todays_bookings, 'week': week, 'upcoming': upcoming,
        'today': today})

@manager_required
@require_POST
def m_slot_block(request):
    """One-click block/open a single slot from today's schedule."""
    from django.utils.dateparse import parse_date, parse_time
    day = parse_date(request.POST.get('date', '') or '')
    tm = parse_time(request.POST.get('time', '') or '')
    if not day or not tm:
        messages.error(request, 'Invalid slot.')
        return redirect('m_slots')
    block, created = SlotBlock.objects.get_or_create(
        date=day, time=tm, defaults={'reason': 'Blocked by manager'})
    if created:
        messages.success(request,
                         f'{day.strftime("%a, %d %b")} {tm.strftime("%I:%M %p")} is now BLOCKED — '
                         'customers can no longer book it.')
    else:
        block.delete()
        messages.success(request,
                         f'{day.strftime("%a, %d %b")} {tm.strftime("%I:%M %p")} is OPEN again.')
    return redirect('m_slots')
# ---------------- Customers ----------------

@manager_required
def m_customers(request):
    spent = Coalesce(Sum('orders__total', filter=~Q(orders__status='cancelled')),
                     Decimal('0'), output_field=DecimalField())
    customers = (Customer.objects
                 .annotate(order_count=Count('orders', distinct=True), spent=spent)
                 .order_by('-spent'))
    q = request.GET.get('q', '').strip()
    if q:
        customers = customers.filter(Q(name__icontains=q) | Q(phone__icontains=q) |
                                     Q(email__icontains=q))
    return render(request, 'dashboard/customers.html', {
        'dash_title': 'Customers', 'customers': customers[:300], 'q': q})


@manager_required
def m_customer_detail(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    service_history = ServiceBooking.objects.filter(
        Q(email__iexact=customer.email) |
        (Q(phone=customer.phone) & ~Q(phone=''))
    ).select_related('service')[:50]
    return render(request, 'dashboard/customer_detail.html', {
        'dash_title': customer.name, 'customer': customer,
        'orders': customer.orders.prefetch_related('items')[:50],
        'service_history': service_history})


# ---------------- Workers / Reviews / Offers ----------------

@manager_required
def m_workers(request):
    return render(request, 'dashboard/workers.html', {
        'dash_title': 'Workers', 'workers': Worker.objects.all()})


@manager_required
def m_worker_form(request, pk=None):
    instance = get_object_or_404(Worker, pk=pk) if pk else None
    if request.method == 'POST':
        form = WorkerForm(request.POST, request.FILES, instance=instance)
        if form.is_valid():
            form.save()
            messages.success(request, 'Worker saved.')
            return redirect('m_workers')
    else:
        form = WorkerForm(instance=instance)
    return render(request, 'dashboard/dash_form.html', {
        'dash_title': 'Edit Worker' if instance else 'Add Worker',
        'form': form, 'cancel_url': 'm_workers', 'is_edit': bool(instance),
        'preview_url': instance.photo.url if instance and instance.photo else None})


@manager_required
@require_POST
def m_worker_delete(request, pk):
    get_object_or_404(Worker, pk=pk).delete()
    messages.success(request, 'Worker deleted.')
    return redirect('m_workers')

# ---------------- Work Monitor ----------------

def _hlabel(h):
    return f'{int(h)}h {int(round((h % 1) * 60))}m' if h else '0h'


@manager_required
def m_monitor(request):
    today = timezone.localdate()
    month_start = today.replace(day=1)
    workers = Worker.objects.filter(is_active=True)

    # Workers on an active job right now
    busy_ids = set(Worker.objects.filter(
        jobs__status__in=('pending', 'confirmed', 'in_progress', 'ready'))
        .values_list('pk', flat=True))

    att_today = {a.worker_id: a for a in
                 Attendance.objects.filter(date=today).select_related('worker')}
    jobs_today_raw = (ServiceBooking.objects
                      .filter(booking_date=today, assigned_workers__isnull=False)
                      .prefetch_related('assigned_workers'))
    jobs_total_raw = (ServiceBooking.objects
                      .filter(assigned_workers__isnull=False, status='completed')
                      .prefetch_related('assigned_workers'))
    jobs_today, jobs_total = {}, {}
    for b in jobs_today_raw:
        for w in b.assigned_workers.all():
            jobs_today[w.pk] = jobs_today.get(w.pk, 0) + 1
    for b in jobs_total_raw:
        for w in b.assigned_workers.all():
            jobs_total[w.pk] = jobs_total.get(w.pk, 0) + 1

    days_month, hours_month = {}, {}
    for a in Attendance.objects.filter(date__gte=month_start, status='present'):
        days_month[a.worker_id] = days_month.get(a.worker_id, 0) + 1
        if a.hours:
            hours_month[a.worker_id] = hours_month.get(a.worker_id, 0) + a.hours

    rows = []
    for w in workers:
        a = att_today.get(w.pk)
        state = 'absent'
        times = '—'
        if a:
            if a.status == 'present' and a.check_in and not a.check_out:
                state = 'working'
                times = f'since {a.check_in.strftime("%I:%M %p").lstrip("0")}'
            elif a.status == 'present' and a.check_out:
                state = 'done'
                times = f'{a.check_in.strftime("%I:%M %p").lstrip("0")} – ' \
                        f'{a.check_out.strftime("%I:%M %p").lstrip("0")}'
            else:
                state = a.status
        rows.append({'worker': w, 'att': a, 'state': state, 'times': times,
                     'jobs_today': jobs_today.get(w.pk, 0),
                     'jobs_total': jobs_total.get(w.pk, 0),
                     'days_month': days_month.get(w.pk, 0),
                     'hours_month': _hlabel(hours_month.get(w.pk, 0))})

    present_now = sum(1 for r in rows if r['state'] == 'working')
    return render(request, 'dashboard/monitor.html', {
        'dash_title': 'Work Monitor', 'rows': rows, 'today': today,
        'present_now': present_now, 'busy_ids': busy_ids,
        'total_hours': _hlabel(sum(hours_month.values()))})


@manager_required
@require_POST
def m_attendance(request):
    worker = get_object_or_404(Worker, pk=request.POST.get('worker'))
    action = request.POST.get('action', '')
    now_t = timezone.localtime().time().replace(second=0, microsecond=0)
    att, _ = Attendance.objects.get_or_create(worker=worker, date=timezone.localdate())
    if action == 'in':
        att.check_in, att.check_out, att.status = now_t, None, 'present'
        messages.success(request, f'{worker.name} checked IN at '
                                  f'{now_t.strftime("%I:%M %p").lstrip("0")}.')
    elif action == 'out':
        att.check_out = now_t
        messages.success(request, f'{worker.name} checked OUT at '
                                  f'{now_t.strftime("%I:%M %p").lstrip("0")} — '
                                  f'{att.hours_label} today.')
    elif action in ('absent', 'leave'):
        att.status = action
        att.check_in = att.check_out = None
        messages.success(request, f'{worker.name} marked as '
                                  f'{"absent" if action == "absent" else "on leave"}.')
    att.save()
    return redirect('m_monitor')


@manager_required
def m_worker_detail(request, pk):
    worker = get_object_or_404(Worker, pk=pk)
    today = timezone.localdate()
    month_start = today.replace(day=1)
    att = (Attendance.objects.filter(worker=worker, date__gte=month_start)
           .order_by('-date'))
    days_present = att.filter(status='present').count()
    hours = sum(a.hours or 0 for a in att)
    return render(request, 'dashboard/worker_detail.html', {
        'dash_title': f'{worker.name} — Work Record', 'worker': worker,
        'att': att, 'days_present': days_present, 'hours_label': _hlabel(hours),
        'jobs_done': worker.jobs.filter(status='completed').count(),
        'jobs_active': worker.jobs.exclude(
            status__in=('cancelled', 'rejected', 'completed')).count(),
        'jobs': worker.jobs.select_related('service')
                     .order_by('-booking_date', '-booking_time')[:40]})


@manager_required
@require_POST
def m_booking_assign(request, pk):
    booking = get_object_or_404(ServiceBooking, pk=pk)
    ids = request.POST.getlist('worker')          # multi-select → list of ids
    booking.assigned_workers.set(Worker.objects.filter(pk__in=ids))
    names = ', '.join(w.name for w in booking.assigned_workers.all()) or 'Unassigned'
    messages.success(request, f'{booking.booking_id} team: {names}.')
    return _safe_next(request, 'm_bookings')

@manager_required
def m_reviews(request):
    return render(request, 'dashboard/reviews_dash.html', {
        'dash_title': 'Reviews', 'reviews': Review.objects.all()})


@manager_required
def m_review_form(request, pk=None):
    instance = get_object_or_404(Review, pk=pk) if pk else None
    if request.method == 'POST':
        form = ReviewForm(request.POST, request.FILES, instance=instance)
        if form.is_valid():
            form.save()
            messages.success(request, 'Review saved.')
            return redirect('m_reviews')
    else:
        form = ReviewForm(instance=instance)
    return render(request, 'dashboard/dash_form.html', {
        'dash_title': 'Edit Review' if instance else 'Add Review',
        'form': form, 'cancel_url': 'm_reviews', 'is_edit': bool(instance),
        'preview_url': instance.photo.url if instance and instance.photo else None})


@manager_required
@require_POST
def m_review_delete(request, pk):
    get_object_or_404(Review, pk=pk).delete()
    messages.success(request, 'Review deleted.')
    return redirect('m_reviews')


@manager_required
def m_offers(request):
    return render(request, 'dashboard/offers.html', {
        'dash_title': 'Offers', 'offers': Offer.objects.prefetch_related('categories')})


@manager_required
def m_offer_form(request, pk=None):
    instance = get_object_or_404(Offer, pk=pk) if pk else None
    if request.method == 'POST':
        form = OfferForm(request.POST, request.FILES, instance=instance)
        if form.is_valid():
            form.save()
            messages.success(request, 'Offer saved.')
            return redirect('m_offers')
    else:
        form = OfferForm(instance=instance)
    return render(request, 'dashboard/dash_form.html', {
        'dash_title': 'Edit Offer' if instance else 'Add Offer',
        'form': form, 'cancel_url': 'm_offers', 'is_edit': bool(instance),
        'preview_url': instance.image.url if instance and instance.image else None})


@manager_required
@require_POST
def m_offer_delete(request, pk):
    get_object_or_404(Offer, pk=pk).delete()
    messages.success(request, 'Offer deleted.')
    return redirect('m_offers')


# ---------------- Analytics / Revenue / Settings ----------------

@manager_required
def m_analytics(request):
    today = timezone.localdate()

    status_counts = dict(Order.objects.values_list('status').annotate(c=Count('id')))

    top_products = list(OrderItem.objects.values('product_name')
                        .annotate(qty=Sum('quantity'),
                                  revenue=Sum(ExpressionWrapper(F('price') * F('quantity'),
                                          output_field=DecimalField())))
                        .order_by('-qty')[:8])

    bookings_by_service = list(ServiceBooking.objects.values('service__name')
                               .annotate(c=Count('id')).order_by('-c')[:8])
    for b in bookings_by_service:
        if not b['service__name']:
            b['service__name'] = 'Unassigned'

    month_start = today.replace(day=1)
    for _ in range(11):
        month_start = (month_start - timedelta(days=1)).replace(day=1)
    rows = (Order.objects.exclude(status='cancelled')
            .filter(created_at__date__gte=month_start)
            .annotate(m=TruncMonth('created_at')).values('m')
            .annotate(revenue=Sum('total'), orders=Count('id')))
    by_month = {timezone.localtime(r['m']).strftime('%Y-%m'): r for r in rows}
    monthly = []
    cursor = month_start
    while cursor <= today.replace(day=1):
        row = by_month.get(cursor.strftime('%Y-%m'))
        monthly.append({'m': cursor.strftime('%Y-%m'),
                        'revenue': float(row['revenue'] or 0) if row else 0,
                        'orders': row['orders'] if row else 0})
        cursor = (cursor + timedelta(days=32)).replace(day=1)

    total_revenue = (Order.objects.exclude(status='cancelled')
                     .aggregate(t=Sum('total'))['t'] or 0)
    total_orders = Order.objects.count()
    month_revenue = (Order.objects.exclude(status='cancelled')
                     .filter(created_at__date__gte=today.replace(day=1))
                     .aggregate(t=Sum('total'))['t'] or 0)
    best_day = DailyRevenue.objects.order_by('-revenue').first()

    totals = {
        'revenue': total_revenue,
        'orders': total_orders,
        'bookings': ServiceBooking.objects.count(),
        'customers': Customer.objects.count(),
        'month_revenue': month_revenue,
        'aov': (float(total_revenue) / total_orders) if total_orders else 0,
        'best_day_revenue': best_day.revenue if best_day else 0,
        'best_day_date': best_day.date if best_day else None,
    }
    return render(request, 'dashboard/analytics.html', {
        'dash_title': 'Analytics', 'status_counts': status_counts,
        'status_choices': list(Order.STATUS),
        'top_products': top_products,
        'bookings_by_service': bookings_by_service,
        'monthly': monthly, 'totals': totals})


@manager_required
def m_revenue(request):
    range_sel = request.GET.get('range', '30')
    if range_sel not in ('week', '7', '30', 'month'):
        range_sel = '30'
    series = _series(range_sel)
    records = DailyRevenue.objects.all()[:60]
    totals = DailyRevenue.objects.aggregate(
        revenue=Sum('revenue'), orders=Sum('orders_count'))
    return render(request, 'dashboard/revenue.html', {
        'dash_title': 'Revenue', 'series': series, 'range_sel': range_sel,
        'records': records,
        'total_revenue': totals['revenue'] or 0, 'total_orders': totals['orders'] or 0})


@manager_required
def m_settings(request):
    site = SiteSettings.load()
    sform = SiteSettingsForm(instance=site)   # always defined — no crash on password errors
    pform = PasswordChangeForm(request.user)
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'password':
            pform = PasswordChangeForm(request.user, request.POST)
            if pform.is_valid():
                pform.save()
                update_session_auth_hash(request, request.user)
                messages.success(request, 'Password changed.')
                return redirect('m_settings')
        else:
            sform = SiteSettingsForm(request.POST, instance=site)
            if sform.is_valid():
                sform.save()
                messages.success(request, 'Business settings saved.')
                return redirect('m_settings')
    return render(request, 'dashboard/settings.html', {
        'dash_title': 'Settings', 'sform': sform, 'pform': pform})