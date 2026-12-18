import json
from datetime import datetime, time, timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .models import (
    Brand,
    Category,
    Customer,
    DailyRevenue,
    Offer,
    Order,
    Product,
    Review,
    Service,
    ServiceBooking,
    SiteSettings,
    SlotBlock,
    Worker,
)
from .whatsapp import booking_message


def _make_png_bytes():
    buf = BytesIO()
    Image.new('RGB', (16, 16), color=(255, 30, 30)).save(buf, format='PNG')
    return buf.getvalue()


@override_settings(
    STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    }
)
class SecurityAndRegressionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()
        self.staff = User.objects.create_superuser('staffmgr', 'mgr@example.com', 'StrongPass!987')
        self.regular_user = User.objects.create_user('rider', 'rider@example.com', 'StrongPass!123')
        self.cat = Category.objects.create(name='Helmets')
        self.brand = Brand.objects.create(name='Yamaha')
        self.product = Product.objects.create(
            name='Carbon Helmet',
            category=self.cat,
            brand=self.brand,
            price=Decimal('10000.00'),
            stock=10,
            is_featured=True,
        )
        self.service = Service.objects.create(
            name='General Service',
            price=Decimal('1500.00'),
            duration='2 hours',
            is_active=True,
        )
        self.worker = Worker.objects.create(name='Tanvir', position='Mechanic', is_active=True)
        self.review = Review.objects.create(customer_name='Imran', rating=5, text='Great work', is_active=True)
        cfg = SiteSettings.load()
        cfg.open_time = time(9, 0)
        cfg.close_time = time(18, 0)
        cfg.total_tables = 2
        cfg.service_duration_minutes = 120
        cfg.slot_interval_minutes = 60
        cfg.closed_days = ''
        cfg.whatsapp_number = '01712345678'
        cfg.save()

    def test_public_pages_render_without_sitelock_crash(self):
        for name in ('home', 'shop', 'services', 'about', 'reviews', 'contact', 'book_service', 'checkout'):
            resp = self.client.get(reverse(name))
            self.assertEqual(resp.status_code, 200, f'{name} returned {resp.status_code}')
        resp = self.client.get(reverse('product_detail', args=[self.product.slug]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Ask Price on WhatsApp')

    def test_home_renders_contact_form_inputs(self):
        resp = self.client.get(reverse('home'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="homeWaForm"')
        self.assertContains(resp, 'name="name"')
        self.assertContains(resp, 'name="message"')

    def test_order_checkout_and_idor_protection(self):
        payload = {
            'name': 'Rakib Hasan',
            'email': 'rakib@example.com',
            'phone': '01711223344',
            'address': 'Dhanmondi, Dhaka',
            'items': json.dumps([{'id': self.product.pk, 'qty': 2}]),
        }
        resp = self.client.post(reverse('place_order'), payload)
        self.assertEqual(resp.status_code, 302)
        order = Order.objects.get()
        self.assertEqual(order.total, Decimal('20000.00'))
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 8)

        # Same browser session can view the order success page
        ok = self.client.get(reverse('order_success', args=[order.order_id]))
        self.assertEqual(ok.status_code, 200)
        self.assertContains(ok, order.order_id)

        # Different unauthenticated session MUST NOT see customer PII (IDOR blocked)
        other_client = Client()
        blocked = other_client.get(reverse('order_success', args=[order.order_id]))
        self.assertEqual(blocked.status_code, 404)

    def test_repeat_order_does_not_overwrite_existing_customer_profile(self):
        c = Customer.objects.create(
            email='victim@example.com',
            name='Original Name',
            phone='01700000000',
            address='Original Address',
        )
        self.client.post(reverse('place_order'), {
            'name': 'Attacker Name',
            'email': 'victim@example.com',
            'phone': '01999999999',
            'address': 'New Delivery Address',
            'items': json.dumps([{'id': self.product.pk, 'qty': 1}]),
        })
        c.refresh_from_db()
        self.assertEqual(c.name, 'Original Name')
        self.assertEqual(c.phone, '01700000000')
        self.assertEqual(c.address, 'Original Address')
        self.assertEqual(Order.objects.get().address, 'New Delivery Address')

    def test_place_order_malformed_json_does_not_500(self):
        resp = self.client.post(reverse('place_order'), {
            'name': 'Rakib',
            'email': 'r@example.com',
            'phone': '01711223344',
            'address': 'Dhaka',
            'items': '"not-a-list"',
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Your cart is empty or invalid')

    def test_booking_and_idor_protection_and_past_slot_rejection(self):
        tomorrow = timezone.localdate() + timedelta(days=1)
        resp = self.client.post(reverse('book_service'), {
            'name': 'Sabbir',
            'email': 'sabbir@example.com',
            'phone': '01711223344',
            'bike_brand': 'Yamaha',
            'bike_model': 'R15',
            'registration_number': 'DHK-1234',
            'service': self.service.pk,
            'booking_date': tomorrow.isoformat(),
            'booking_time': '10:00',
            'message': 'Check brakes',
        })
        self.assertEqual(resp.status_code, 302)
        booking = ServiceBooking.objects.get()

        # Same session sees booking details
        ok = self.client.get(reverse('booking_success') + f'?bid={booking.booking_id}')
        self.assertEqual(ok.status_code, 200)
        self.assertContains(ok, booking.booking_id)
        self.assertContains(ok, booking.phone)

        # Unrelated session gets NO PII
        other_client = Client()
        anon = other_client.get(reverse('booking_success') + f'?bid={booking.booking_id}')
        self.assertEqual(anon.status_code, 200)
        self.assertNotContains(anon, booking.booking_id)
        self.assertNotContains(anon, booking.phone)

        # Past slot today is rejected deterministically
        from .forms import BookingForm
        fake_now = timezone.make_aware(datetime.combine(timezone.localdate(), time(15, 0)))
        with patch('store.forms.timezone.localtime', return_value=fake_now):
            form = BookingForm({
                'name': 'Late Rider',
                'email': 'late@example.com',
                'phone': '01711223344',
                'bike_brand': 'Yamaha',
                'bike_model': 'FZ',
                'registration_number': 'DHK-7777',
                'service': self.service.pk,
                'booking_date': fake_now.date().isoformat(),
                'booking_time': '09:00',
            })
            self.assertFalse(form.is_valid())
            self.assertIn('already passed', str(form.errors))

    def test_rate_limit_ignores_spoofed_x_forwarded_for(self):
        for i in range(5):
            self.client.post(
                reverse('book_service'),
                {'name': f'Spam {i}'},
                HTTP_X_FORWARDED_FOR=f'203.0.113.{i + 1}',
            )
        resp = self.client.post(
            reverse('book_service'),
            {'name': 'Spam 6'},
            HTTP_X_FORWARDED_FOR='203.0.113.99',
        )
        self.assertEqual(resp.status_code, 302)
        msgs = [str(m) for m in resp.wsgi_request._messages]
        self.assertTrue(any('Too many submissions' in m for m in msgs))

    def test_manager_authorization_boundaries(self):
        # Anonymous redirected to manager login
        resp = self.client.get(reverse('dashboard'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn('/manager/login/', resp['Location'])

        # Non-staff user cannot access manager dashboard
        self.client.force_login(self.regular_user)
        resp = self.client.get(reverse('dashboard'))
        self.assertEqual(resp.status_code, 302)

    def test_dashboard_xss_delete_confirm_escaped(self):
        self.product.name = "Helmet');alert(1);//"
        self.product.save()
        self.client.force_login(self.staff)
        resp = self.client.get(reverse('m_products'))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, "onsubmit=\"return confirm('Delete")
        self.assertContains(resp, 'data-confirm=')

    def test_open_redirect_prevented_in_m_booking_assign(self):
        tomorrow = timezone.localdate() + timedelta(days=1)
        booking = ServiceBooking.objects.create(
            name='Ali',
            email='ali@example.com',
            phone='01711223344',
            bike_brand='Hero',
            bike_model='Thriller',
            registration_number='DHK-9999',
            service=self.service,
            booking_date=tomorrow,
            booking_time=time(10, 0),
        )
        self.client.force_login(self.staff)
        resp = self.client.post(
            reverse('m_booking_assign', args=[booking.pk]),
            {'worker': [self.worker.pk], 'next': 'https://evil.example.com/phish'},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp['Location'], reverse('m_bookings'))

    def test_order_status_revenue_and_stock_reversal(self):
        c = Customer.objects.create(email='buyer@example.com', name='Buyer', phone='01711223344')
        order = Order.objects.create(customer=c, total=Decimal('10000.00'), subtotal=Decimal('10000.00'))
        order.items.create(product=self.product, product_name=self.product.name, price=Decimal('10000.00'), quantity=3)
        self.product.stock = 7
        self.product.save()

        self.client.force_login(self.staff)
        # Complete order -> records revenue
        self.client.post(reverse('m_order_status', args=[order.pk]), {'status': 'completed'})
        order.refresh_from_db()
        self.assertTrue(order.revenue_recorded)
        dr = DailyRevenue.objects.get(date=timezone.localdate())
        self.assertEqual(dr.revenue, Decimal('10000.00'))

        # Transition completed -> ready -> cancelled must still revert revenue & restore stock
        self.client.post(reverse('m_order_status', args=[order.pk]), {'status': 'ready'})
        self.client.post(reverse('m_order_status', args=[order.pk]), {'status': 'cancelled'})
        order.refresh_from_db()
        self.product.refresh_from_db()
        dr.refresh_from_db()
        self.assertFalse(order.revenue_recorded)
        self.assertTrue(order.stock_restored)
        self.assertEqual(self.product.stock, 10)
        self.assertEqual(dr.revenue, Decimal('0.00'))

        # Reopening cancelled order re-deducts stock
        self.client.post(reverse('m_order_status', args=[order.pk]), {'status': 'confirmed'})
        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertFalse(order.stock_restored)
        self.assertEqual(self.product.stock, 7)

    def test_offer_discount_capped_and_whatsapp_booking_message(self):
        self.client.force_login(self.staff)
        resp = self.client.post(reverse('m_offer_add'), {
            'title': 'Too Big',
            'discount_percent': 150,
            'start_date': timezone.localdate().isoformat(),
            'end_date': timezone.localdate().isoformat(),
            'is_active': True,
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Discount must be between 1% and 100%.')

        # Ensure rich booking_message with end time is active
        tomorrow = timezone.localdate() + timedelta(days=1)
        booking = ServiceBooking.objects.create(
            name='Rafi',
            email='rafi@example.com',
            phone='01711223344',
            bike_brand='Bajaj',
            bike_model='Pulsar',
            registration_number='DHK-5555',
            service=self.service,
            booking_date=tomorrow,
            booking_time=time(10, 0),
        )
        msg = booking_message(booking)
        self.assertIn('12:00 PM', msg)

    def test_image_upload_rejects_bad_extension(self):
        self.client.force_login(self.staff)
        bad_file = SimpleUploadedFile('evil.svg', b'<svg></svg>', content_type='image/svg+xml')
        resp = self.client.post(reverse('m_category_add') if False else reverse('m_categories'), {
            'name': 'BadCat',
            'image': bad_file,
        })
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Category.objects.filter(name='BadCat').exists())

        good_file = SimpleUploadedFile('valid.png', _make_png_bytes(), content_type='image/png')
        resp = self.client.post(reverse('m_categories'), {
            'name': 'GoodCat',
            'image': good_file,
        })
        self.assertEqual(resp.status_code, 302)
        cat = Category.objects.get(name='GoodCat')
        self.assertTrue(cat.image.name.endswith('.png'))
        cat.image.delete(save=False)

    def test_all_dashboard_views_and_pos_and_slots(self):
        self.client.force_login(self.staff)
        dash_pages = (
            'dashboard', 'm_orders', 'm_offline_order', 'm_products', 'm_categories',
            'm_brands', 'm_inventory', 'm_services', 'm_bookings', 'm_slots',
            'm_monitor', 'm_customers', 'm_workers', 'm_reviews', 'm_offers',
            'm_analytics', 'm_revenue', 'm_settings',
        )
        for name in dash_pages:
            resp = self.client.get(reverse(name))
            self.assertEqual(resp.status_code, 200, f'Dashboard {name} returned {resp.status_code}')

        # Offline POS rejects empty price instead of coercing to 0
        resp = self.client.post(reverse('m_offline_order'), {
            'name': 'Walkin',
            'phone': '01711223344',
            'items': json.dumps([{'id': self.product.pk, 'qty': 1, 'price': ''}]),
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Order.objects.count(), 0)

        # Offline POS creates order with valid price
        resp = self.client.post(reverse('m_offline_order'), {
            'name': 'Walkin',
            'phone': '01711223344',
            'items': json.dumps([{'id': self.product.pk, 'qty': 2, 'price': '9500'}]),
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Order.objects.count(), 1)
        order = Order.objects.get()
        self.assertEqual(order.total, Decimal('19000.00'))

        # Receipt page excludes toolbar in downloadReceipt script logic
        rcp = self.client.get(reverse('m_receipt', args=[order.order_id]))
        self.assertEqual(rcp.status_code, 200)
        self.assertContains(rcp, "clone.querySelectorAll('.toolbar, script')")

        # Slot rules validation error is visible and rulesBox opens
        slot_resp = self.client.post(reverse('m_slots'), {
            'total_tables': 4,
            'service_duration_minutes': 120,
            'slot_interval_minutes': 60,
            'open_time': '18:00:00',
            'close_time': '09:00:00',
        })
        self.assertEqual(slot_resp.status_code, 200)
        self.assertContains(slot_resp, 'Closing time must be AFTER the opening time')
        self.assertContains(slot_resp, 'id="rulesBox" open')

    def test_shop_filters_and_pagination_links(self):
        resp = self.client.get(reverse('shop') + '?category=helmets&brand=yamaha&q=Carbon&stock=in')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Carbon Helmet')
        self.assertContains(resp, '<input type="hidden" name="brand" value="yamaha">')
