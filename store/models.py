import random
import string
import uuid
from decimal import Decimal
from urllib.parse import quote

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.text import slugify


class TimeStamped(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Category(TimeStamped):
    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=140, unique=True, blank=True)
    image = models.ImageField(upload_to='categories/', blank=True, null=True)

    class Meta:
        ordering = ('name',)
        verbose_name_plural = 'Categories'

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name) or uuid.uuid4().hex[:10]
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


def product_image_path(instance, filename):
    return f'products/{uuid.uuid4().hex[:10]}_{filename}'


class Product(TimeStamped):
    BADGES = (('none', 'None'), ('new', 'New'), ('hot', 'Hot'), ('sale', 'Sale'))

    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    category = models.ForeignKey(Category, related_name='products', on_delete=models.CASCADE)
    image = models.ImageField(upload_to=product_image_path, blank=True, null=True)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    old_price = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    stock = models.PositiveIntegerField(default=0)
    rating = models.FloatField(default=4.5, validators=[MinValueValidator(0), MaxValueValidator(5)])
    reviews_count = models.PositiveIntegerField(default=0)
    badge = models.CharField(max_length=10, choices=BADGES, default='none')
    is_featured = models.BooleanField(default=False)
    low_stock_threshold = models.PositiveIntegerField(default=5)

    class Meta:
        ordering = ('-created_at',)

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name) or 'product'
            slug = base
            while Product.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f'{base}-{uuid.uuid4().hex[:4]}'
            self.slug = slug
        super().save(*args, **kwargs)

    @property
    def in_stock(self):
        return self.stock > 0

    @property
    def is_low_stock(self):
        return 0 < self.stock <= self.low_stock_threshold

    @property
    def discount_percent(self):
        if self.old_price and self.old_price > self.price:
            return int(round((1 - float(self.price) / float(self.old_price)) * 100))
        return 0

    # ---- Automatic offer pricing ----

    @property
    def best_offer(self):
        """The running offer with the biggest discount that applies to this product."""
        offers = [o for o in Offer.running() if o.applies_to(self)]
        return max(offers, key=lambda o: o.discount_percent, default=None)

    @property
    def offer_discount_percent(self):
        offer = self.best_offer
        return offer.discount_percent if offer else 0

    @property
    def final_price(self):
        """The price actually charged: price minus the best running offer."""
        offer = self.best_offer
        if not offer:
            return self.price
        return (self.price * Decimal(100 - offer.discount_percent) / Decimal(100)
                ).quantize(Decimal('0.01'))

    @property
    def display_old_price(self):
        """The 'was' price to strike through while an offer is running."""
        offer = self.best_offer
        if offer:
            return self.old_price or self.price
        return self.old_price

    @property
    def total_discount_percent(self):
        base = self.display_old_price
        if base and base > self.final_price:
            return int((1 - float(self.final_price) / float(base)) * 100 + 0.5)
        return 0

    @property
    def image_url(self):
        if self.image:
            return self.image.url
        return f'https://picsum.photos/seed/{self.slug or "gum"}/640/480'

    def __str__(self):
        return self.name


class Service(TimeStamped):
    name = models.CharField(max_length=150)
    icon = models.CharField(max_length=60, default='bi-wrench',
                            help_text='Bootstrap Icons class, e.g. bi-gear-wide-connected')
    price = models.DecimalField(max_digits=10, decimal_places=2)
    duration = models.CharField(max_length=60, default='1-2 hours')
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to='services/', blank=True, null=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ('name',)

    def __str__(self):
        return self.name


class Customer(TimeStamped):
    name = models.CharField(max_length=150)
    email = models.EmailField(unique=True, blank=False)
    phone = models.CharField(max_length=30, blank=True)
    address = models.TextField(blank=True)

    class Meta:
        ordering = ('-created_at',)

    @property
    def total_orders(self):
        return self.orders.count()

    @property
    def total_spent(self):
        agg = self.orders.exclude(status='cancelled').aggregate(t=models.Sum('total'))
        return agg['t'] or 0

    def __str__(self):
        return f'{self.name} ({self.email})'


class Order(TimeStamped):
    STATUS = (
        ('pending', 'Pending'), ('confirmed', 'Confirmed'), ('in_progress', 'In Progress'),
        ('ready', 'Ready'), ('completed', 'Completed'), ('cancelled', 'Cancelled'),
    )
    SOURCE = (('online', 'Online'), ('offline', 'Offline'))

    order_id = models.CharField(max_length=24, unique=True, editable=False)
    customer = models.ForeignKey(Customer, related_name='orders', on_delete=models.CASCADE)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=20, choices=STATUS, default='pending')
    source = models.CharField(max_length=10, choices=SOURCE, default='online')
    address = models.TextField(blank=True)
    revenue_recorded = models.BooleanField(default=False)
    stock_restored = models.BooleanField(default=False)

    class Meta:
        ordering = ('-created_at',)

    def _generate_order_id(self):
        while True:
            candidate = 'GUM-{}-{}'.format(
                timezone.localdate().strftime('%y%m%d'),
                ''.join(random.choices(string.digits, k=5)),
            )
            if not Order.objects.filter(order_id=candidate).exists():
                return candidate

    def save(self, *args, **kwargs):
        if not self.order_id:
            self.order_id = self._generate_order_id()
        super().save(*args, **kwargs)

    @property
    def items_total(self):
        return sum(i.quantity for i in self.items.all())

    def __str__(self):
        return self.order_id


class OrderItem(TimeStamped):
    order = models.ForeignKey(Order, related_name='items', on_delete=models.CASCADE)
    product = models.ForeignKey(Product, related_name='order_items', on_delete=models.SET_NULL,
                                blank=True, null=True)
    product_name = models.CharField(max_length=200)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField(default=1)

    @property
    def line_total(self):
        return self.price * self.quantity

    def __str__(self):
        return f'{self.product_name} x{self.quantity}'


class ServiceBooking(TimeStamped):
    STATUS = (
        ('pending', 'Pending'), ('confirmed', 'Confirmed'), ('rejected', 'Rejected'),
        ('rescheduled', 'Rescheduled'), ('in_progress', 'In Progress'), ('ready', 'Ready'),
        ('completed', 'Completed'), ('cancelled', 'Cancelled'),
    )

    booking_id = models.CharField(max_length=24, unique=True, editable=False)
    name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=30)
    bike_brand = models.CharField(max_length=80)
    bike_model = models.CharField(max_length=80)
    registration_number = models.CharField(max_length=40)
    service = models.ForeignKey(Service, related_name='bookings', on_delete=models.SET_NULL,
                                blank=True, null=True)
    booking_date = models.DateField()
    booking_time = models.TimeField()
    message = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default='pending')

    class Meta:
        ordering = ('-created_at',)

    def _generate_booking_id(self):
        while True:
            candidate = 'GBK-' + ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
            if not ServiceBooking.objects.filter(booking_id=candidate).exists():
                return candidate

    def save(self, *args, **kwargs):
        if not self.booking_id:
            self.booking_id = self._generate_booking_id()
        super().save(*args, **kwargs)

    @property
    def bike(self):
        return f'{self.bike_brand} {self.bike_model}'

    def __str__(self):
        return self.booking_id


def person_photo_path(instance, filename):
    return f'people/{uuid.uuid4().hex[:10]}_{filename}'


class Worker(TimeStamped):
    name = models.CharField(max_length=150)
    photo = models.ImageField(upload_to=person_photo_path, blank=True, null=True)
    position = models.CharField(max_length=100)
    specialization = models.CharField(max_length=150, blank=True)
    experience_years = models.PositiveIntegerField(default=1)
    phone = models.CharField(max_length=30, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ('name',)

    @property
    def photo_url(self):
        if self.photo:
            return self.photo.url
        return ('https://ui-avatars.com/api/?name={}&background=111111&color=ffffff'
                '&size=480&bold=true'.format(quote(self.name)))

    def __str__(self):
        return self.name


class Review(TimeStamped):
    customer_name = models.CharField(max_length=150)
    photo = models.ImageField(upload_to=person_photo_path, blank=True, null=True)
    rating = models.PositiveSmallIntegerField(default=5, validators=[MinValueValidator(1), MaxValueValidator(5)])
    text = models.TextField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ('-created_at',)

    @property
    def photo_url(self):
        if self.photo:
            return self.photo.url
        return ('https://ui-avatars.com/api/?name={}&background=FF1E1E&color=ffffff'
                '&size=240&bold=true'.format(quote(self.customer_name)))

    def __str__(self):
        return f'{self.customer_name} ({self.rating}★)'


class Offer(TimeStamped):
    title = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    discount_percent = models.PositiveIntegerField(default=10)
    image = models.ImageField(upload_to='offers/', blank=True, null=True)
    start_date = models.DateField()
    end_date = models.DateField()
    is_active = models.BooleanField(default=True)
    categories = models.ManyToManyField(Category, blank=True, related_name='offers',
                                        help_text='Leave empty to apply the discount to ALL products.')

    class Meta:
        ordering = ('-start_date',)

    @property
    def is_running(self):
        today = timezone.localdate()
        return self.is_active and self.start_date <= today <= self.end_date

    @classmethod
    def running(cls):
        """All currently-running offers."""
        today = timezone.localdate()
        return cls.objects.filter(is_active=True, start_date__lte=today, end_date__gte=today)

    def applies_to(self, product):
        cats = self.categories.all()
        return not cats or cats.filter(pk=product.category_id).exists()

    @property
    def applies_label(self):
        cats = list(self.categories.all())
        if not cats:
            return 'All products'
        names = ', '.join(c.name for c in cats[:3])
        return f'{names}…' if len(cats) > 3 else names

    @property
    def image_url(self):
        if self.image:
            return self.image.url
        return f'https://picsum.photos/seed/offer{self.pk or "x"}/800/500'

    def __str__(self):
        return self.title


class DailyRevenue(TimeStamped):
    date = models.DateField(unique=True)
    orders_count = models.PositiveIntegerField(default=0)
    revenue = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        ordering = ('-date',)

    @classmethod
    def record(cls, day, amount, orders=1):
        obj, _ = cls.objects.get_or_create(date=day)
        obj.revenue = (obj.revenue or 0) + amount
        obj.orders_count = (obj.orders_count or 0) + orders
        obj.save()
        return obj

    @classmethod
    def remove(cls, day, amount, orders=1):
        try:
            obj = cls.objects.get(date=day)
        except cls.DoesNotExist:
            return
        obj.revenue = max(0, (obj.revenue or 0) - amount)
        obj.orders_count = max(0, (obj.orders_count or 0) - orders)
        obj.save()

    def __str__(self):
        return f'{self.date} — {self.revenue}'


class SiteSettings(models.Model):
    business_name = models.CharField(max_length=120, default='GEAR UP MOTORS')
    email = models.EmailField(default='hello@gearupmotors.com')
    phone = models.CharField(max_length=30, default='+880 1700-000000')
    address = models.CharField(max_length=220, default='House 12, Road 7, Dhanmondi, Dhaka 1205')
    opening_hours = models.CharField(max_length=120, default='Sat – Thu: 9:00 AM – 8:00 PM · Friday: Closed')

    class Meta:
        verbose_name = 'Site Settings'
        verbose_name_plural = 'Site Settings'

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return 'Site Settings'