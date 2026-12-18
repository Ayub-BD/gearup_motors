"""Creates a manager account, site settings, and realistic demo data (all real DB rows)."""
import os
import random
import secrets
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.utils import timezone

from store.models import (Brand, Category, Customer, DailyRevenue, Offer, Order, OrderItem,
                          Product, Review, Service, ServiceBooking, SiteSettings, Worker)

CATS = ['Engine Parts', 'Brake Parts', 'Tires', 'Helmets', 'Gloves', 'Riding Gear',
        'Electrical', 'Accessories', 'Maintenance']
PRODUCTS = [
    ('Racing Air Filter Pro', 'Engine Parts', 3200, 3900, 'New', True),
    ('High-Lift Camshaft', 'Engine Parts', 18500, None, 'Hot', True),
    ('Sintered Brake Pads', 'Brake Parts', 2450, 2900, 'Sale', True),
    ('Braided Steel Brake Line', 'Brake Parts', 1800, None, 'none', False),
    ('Dual Compound Sport Tire', 'Tires', 14500, 16000, 'Hot', True),
    ('Tubeless Alloy Rim', 'Tires', 8900, None, 'none', False),
    ('Full Face Carbon Helmet', 'Helmets', 21000, 25000, 'New', True),
    ('Modular Touring Helmet', 'Helmets', 16500, None, 'none', True),
    ('Leather Track Gloves', 'Gloves', 4200, 5000, 'Sale', False),
    ('Summer Mesh Riding Gloves', 'Gloves', 2400, None, 'none', False),
    ('Armored Riding Jacket', 'Riding Gear', 18500, 22000, 'Hot', True),
    ('Waterproof Riding Pants', 'Riding Gear', 12900, None, 'none', False),
    ('LED Headlight Conversion Kit', 'Electrical', 5600, 6800, 'Sale', True),
    ('Lithium Ion Battery 12V', 'Electrical', 9800, None, 'none', False),
    ('Quick Shifter Module', 'Accessories', 22000, None, 'New', False),
    ('Machined Bar End Mirrors', 'Accessories', 3600, 4200, 'none', False),
    ('Chain Cleaning & Lube Kit', 'Maintenance', 1450, None, 'none', False),
    ('Full Synthetic Engine Oil 4L', 'Maintenance', 3200, 3800, 'Sale', True),
    ('Adjustable Rear Suspension', 'Accessories', 34000, None, 'none', False),
    ('Titanium Exhaust System', 'Engine Parts', 58000, 64000, 'Hot', True),
]
SERVICES = [
    ('General Service', 'bi-wrench', 1500, '1-2 hours'),
    ('Engine Service', 'bi-gear-wide-connected', 4500, '3-5 hours'),
    ('Brake Service', 'bi-stop-circle', 2200, '1-2 hours'),
    ('Oil Change', 'bi-droplet', 950, '30 minutes'),
    ('Tire Service', 'bi-circle-half', 800, '45 minutes'),
    ('Electrical Service', 'bi-lightning-charge', 1800, '1-3 hours'),
    ('Full Bike Inspection', 'bi-clipboard-check', 1200, '2 hours'),
]
WORKERS = [
    ('Tanvir Ahmed', 'Head Mechanic', 'Engine rebuilding & tuning', 12),
    ('Sabbir Hossain', 'Senior Technician', 'Electrical & diagnostics', 8),
    ('Rafiul Karim', 'Brake & Suspension Specialist', 'Brakes, suspension, tires', 6),
    ('Mehedi Hasan', 'Service Advisor', 'Customer service & bookings', 4),
]
REVIEWS = [
    ('Imran Chowdhury', 5, 'Best workshop in the city. My bike has never run this smooth — the team genuinely cares about every bolt.'),
    ('Nafis Rahman', 5, 'Ordered a full set of gear online, got it next day with everything perfectly packed. Premium experience.'),
    ('Shakib Al Amin', 4, 'Booked a full inspection online in 30 seconds. Got the confirmation email instantly and the service was flawless.'),
    ('Ridwan Kabir', 5, 'The offline store is stunning. Staff walked me through every helmet option without any pushy sales talk.'),
    ('Arif Mahmud', 5, 'They rebuilt my engine after a breakdown and it now runs better than factory. Worth every taka.'),
    ('Fahim Shahriar', 4, 'Great prices on genuine parts and honest advice. The weekly service reminders are a nice touch.'),
]


class Command(BaseCommand):
    help = 'Seed demo data + manager account'

    def handle(self, *args, **options):
        SiteSettings.load()

        if not User.objects.filter(username='manager').exists():
            password = os.environ.get('DJANGO_MANAGER_PASSWORD') or secrets.token_urlsafe(12)
            User.objects.create_superuser('manager', 'manager@gearupmotors.com',
                                          password)
            if os.environ.get('DJANGO_MANAGER_PASSWORD'):
                self.stdout.write(self.style.SUCCESS('Manager account created for username "manager".'))
            else:
                self.stdout.write(self.style.SUCCESS(
                    f'Manager account created → manager / {password} (change this password after first login)'
                ))

        cats = {}
        for name in CATS:
            cats[name], _ = Category.objects.get_or_create(name=name)

        products = []
        for name, cat, price, old, badge, featured in PRODUCTS:
            p, created = Product.objects.get_or_create(
                name=name,
                defaults={'category': cats[cat], 'price': price, 'old_price': old,
                          'badge': badge, 'is_featured': featured,
                          'stock': random.randint(3, 40), 'rating': round(random.uniform(4.2, 5), 1),
                          'reviews_count': random.randint(8, 240),
                          'description': f'Genuine GEAR UP MOTORS {name}. Built for riders '
                                         f'who expect more — tested on track and street.'})
            products.append(p)

        brand_objs = []
        for name in ['Hero', 'Yamaha', 'Bajaj', 'TVS', 'Royal Enfield']:
            b, _ = Brand.objects.get_or_create(name=name)
            brand_objs.append(b)
        for i, p in enumerate(Product.objects.filter(brand__isnull=True)):
            p.brand = brand_objs[i % len(brand_objs)]
            p.save(update_fields=['brand'])

        services = []
        for name, icon, price, duration in SERVICES:
            s, _ = Service.objects.get_or_create(
                name=name, defaults={'icon': icon, 'price': price, 'duration': duration,
                                     'description': f'Professional {name.lower()} performed by '
                                                    f'certified technicians with genuine parts.'})
            services.append(s)

        for name, position, spec, exp in WORKERS:
            Worker.objects.get_or_create(name=name, defaults={
                'position': position, 'specialization': spec, 'experience_years': exp,
                'phone': f'+880 17{random.randint(10000000, 99999999)}'})

        for name, rating, text in REVIEWS:
            Review.objects.get_or_create(customer_name=name, defaults={
                'rating': rating, 'text': text})

        today = timezone.localdate()
        Offer.objects.get_or_create(title='Monsoon Service Combo', defaults={
            'description': 'Full general service + chain maintenance + free 21-point inspection.',
            'discount_percent': 20, 'start_date': today - timedelta(days=5),
            'end_date': today + timedelta(days=25)})

        # Real historical orders so dashboard charts/revenue are DB-driven from day one
        demo_customer, _ = Customer.objects.get_or_create(
            email='rakib@example.com', defaults={'name': 'Rakib Hasan',
                                                 'phone': '+880 1711-223344',
                                                 'address': 'Banani, Dhaka'})
        for days_ago in range(6, 0, -1):
            day = today - timedelta(days=days_ago)
            for _ in range(random.randint(1, 3)):
                order = Order.objects.create(customer=demo_customer, source='offline',
                                             status='completed', address='In-store purchase')
                total = 0
                for p in random.sample(products, random.randint(1, 3)):
                    qty = random.randint(1, 2)
                    OrderItem.objects.create(order=order, product=p, product_name=p.name,
                                             price=p.price, quantity=qty)
                    total += p.price * qty
                order.subtotal = order.total = total
                order.revenue_recorded = True
                order.save()
                DailyRevenue.record(day, order.total, 1)

        ServiceBooking.objects.get_or_create(
            booking_id='GBK-DEMO01', defaults={
                'name': 'Rakib Hasan', 'email': 'rakib@example.com', 'phone': '+880 1711-223344',
                'bike_brand': 'Yamaha', 'bike_model': 'R15 V3', 'registration_number': 'DHK-1122',
                'service': services[0], 'booking_date': today + timedelta(days=2),
                'booking_time': '11:30', 'message': 'Please check the chain tension too.'})

        count = sum(len(m) for m in (PRODUCTS, SERVICES))
        self.stdout.write(self.style.SUCCESS(
            f'Seeded {count}+ records, {len(REVIEWS)} reviews, historical orders & revenue.'))