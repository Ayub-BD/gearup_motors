import json
import uuid
from datetime import timedelta
from decimal import Decimal
from functools import wraps
from django.db import transaction, IntegrityError

from django.contrib import messages
from django.contrib.auth import (login as auth_login, logout as auth_logout,
                                 update_session_auth_hash)
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.db import transaction
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import Coalesce, TruncMonth
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import (CategoryForm, OfferForm, ProductForm, ReviewForm, ServiceForm,
                    SiteSettingsForm, WorkerForm)
from .models import (Category, Customer, DailyRevenue, Offer, Order, OrderItem,
                     Product, Review, Service, ServiceBooking, SiteSettings, Worker)
from .utils import send_html_email

ORDER_STATUS_EMAILS = {'confirmed', 'completed', 'cancelled', 'ready'}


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
    order = get_object_or_404(Order, pk=pk)
    new = request.POST.get('status', '')
    if new not in dict(Order.STATUS):
        messages.error(request, 'Invalid status.')
        return redirect('m_order_detail', pk=pk)
    old = order.status
    order.status = new
    today = timezone.localdate()
    if new == 'completed' and not order.revenue_recorded:
        DailyRevenue.record(today, order.total, 1)
        order.revenue_recorded = True
    if new == 'cancelled':
        # Revenue was recorded on the day the order was COMPLETED — remove it
        # from that day's record, not from today's.
        revenue_day = order.updated_at.date() if order.revenue_recorded else today
        if old == 'completed' and order.revenue_recorded:
            DailyRevenue.remove(revenue_day, order.total, 1)
            order.revenue_recorded = False
        if not order.stock_restored:
            for item in order.items.all():
                if item.product:
                    item.product.stock += item.quantity
                    item.product.save(update_fields=['stock'])
            order.stock_restored = True
    order.save()
    if new in ORDER_STATUS_EMAILS and old != new:
        send_html_email(f'Order {order.order_id} — {order.get_status_display()}',
                        order.customer.email, 'emails/order_status.html', {'order': order})
    messages.success(request, f'Order {order.order_id} marked as {order.get_status_display()}.')
    return _safe_next(request, 'm_order_detail', pk=pk)


# ---------------- Offline POS + receipt ----------------
@manager_required
def m_offline_order(request):
    products = Product.objects.filter(stock__gt=0).order_by('name')
    data = [{'id': p.id, 'name': p.name, 'price': float(p.final_price), 'stock': p.stock}
            for p in products]
    if request.method == 'POST':
        try:
            items = json.loads(request.POST.get('items', '[]'))
        except json.JSONDecodeError:
            items = []
        name = request.POST.get('name', '').strip()
        phone = request.POST.get('phone', '').strip()
        email = request.POST.get('email', '').strip()
        if not items:
            messages.error(request, 'Add at least one product.')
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
                            # Another request created the same customer a moment ago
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
                        qty = max(1, int(it.get('qty', 1)))
                    except (TypeError, ValueError):
                        qty = 1
                    product = Product.objects.select_for_update().filter(pk=it.get('id')).first()
                    if not product:
                        raise ValueError('A selected product no longer exists.')
                    if product.stock < qty:
                        raise ValueError(f'Only {product.stock} in stock for {product.name}.')
                    product.stock -= qty
                    product.save(update_fields=['stock'])
                    # final_price = price minus the best running offer (price if none)
                    final_price = product.final_price
                    OrderItem.objects.create(order=order, product=product,
                                             product_name=product.name,
                                             price=final_price, quantity=qty)
                    total += final_price * qty
                order.subtotal = order.total = total
                order.revenue_recorded = True
                order.save()
                DailyRevenue.record(timezone.localdate(), order.total, 1)
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect('m_offline_order')
        if email:
            send_html_email(f'Receipt — {order.order_id}', email,
                            'emails/order_placed.html', {'order': order})
        messages.success(request, f'Offline order {order.order_id} created.')
        return redirect('m_receipt', order.order_id)
    return render(request, 'dashboard/offline_order.html', {
        'dash_title': 'Create Offline Order', 'products_json': data})


@manager_required
def m_receipt(request, order_id):
    order = get_object_or_404(Order.objects.select_related('customer').prefetch_related('items'),
                              order_id=order_id)
    return render(request, 'dashboard/receipt.html', {'order': order})


# ---------------- Products / Categories / Inventory ----------------

@manager_required
def m_products(request):
    products = Product.objects.select_related('category')
    q = request.GET.get('q', '').strip()
    cat = request.GET.get('category', '')
    if q:
        products = products.filter(Q(name__icontains=q) | Q(category__name__icontains=q))
    if cat:
        products = products.filter(category__slug=cat)
    return render(request, 'dashboard/products.html', {
        'dash_title': 'Products', 'products': products[:300],
        'categories': Category.objects.all(), 'q': q, 'cat': cat})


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
    return render(request, 'dashboard/inventory.html', {
        'dash_title': 'Inventory', 'products': products[:300], 'f': f, 'counts': counts})


# ---------------- Services ----------------

@manager_required
def m_services(request):
    return render(request, 'dashboard/services.html', {
        'dash_title': 'Services', 'services': Service.objects.all()})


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
    bookings = ServiceBooking.objects.select_related('service')
    status = request.GET.get('status', '')
    q = request.GET.get('q', '').strip()
    if status in dict(ServiceBooking.STATUS):
        bookings = bookings.filter(status=status)
    if q:
        bookings = bookings.filter(Q(booking_id__icontains=q) | Q(name__icontains=q) |
                                   Q(phone__icontains=q) | Q(bike_brand__icontains=q))
    return render(request, 'dashboard/bookings.html', {
        'dash_title': 'Bookings', 'bookings': bookings[:300],
        'status': status, 'q': q, 'statuses': ServiceBooking.STATUS})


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
    if new != old and new in ('confirmed', 'rejected', 'rescheduled', 'completed', 'cancelled'):
        subject = f'Booking {booking.booking_id} — {booking.get_status_display()}'
        send_html_email(subject, booking.email, 'emails/booking_status.html',
                        {'booking': booking})
    messages.success(request,
                     f'Booking {booking.booking_id} → {booking.get_status_display()}.'
                     + (' Customer emailed.' if new == 'confirmed' else ''))
    return redirect('m_bookings')


# ---------------- Customers ----------------

@manager_required
def m_customers(request):
    # related_name is `orders` (NOT `order`) — plus distinct=True so the Sum()
    # join doesn't inflate the order count.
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
    # Match bookings by email, or by phone (ignoring customers with empty phone
    # so they don't accidentally match every booking with an empty phone).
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
        'dash_title': 'Offers', 'offers': Offer.objects.all()})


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

    # ---- 12-month revenue trend, every month filled (0 when no sales) ----
    month_start = today.replace(day=1)
    for _ in range(11):
        month_start = (month_start - timedelta(days=1)).replace(day=1)
    rows = (Order.objects.exclude(status='cancelled')
            .filter(created_at__gte=month_start)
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

    # ---- Manager-context numbers ----
    total_revenue = (Order.objects.exclude(status='cancelled')
                     .aggregate(t=Sum('total'))['t'] or 0)
    total_orders = Order.objects.count()
    month_revenue = (Order.objects.exclude(status='cancelled')
                     .filter(created_at__gte=today.replace(day=1))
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
    else:
        sform = SiteSettingsForm(instance=site)
    return render(request, 'dashboard/settings.html', {
        'dash_title': 'Settings', 'sform': sform, 'pform': pform})