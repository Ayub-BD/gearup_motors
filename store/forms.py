import datetime as _dt
import os
from datetime import datetime, timedelta

from django import forms
from django.utils import timezone

from .models import (Brand, Category, Offer, Product, Review, Service, ServiceBooking,
                     SiteSettings, SlotBlock, Worker)

ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024


def validate_image_upload(uploaded):
    """Enforce allowed extensions and max size on uploaded images."""
    if not uploaded:
        return uploaded
    # Existing FieldFile instances on model edit don't carry content_type unless newly uploaded
    if hasattr(uploaded, 'content_type'):
        ext = os.path.splitext(uploaded.name or '')[1].lower()
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            raise forms.ValidationError('Please upload a JPG, PNG, or WebP image.')
        if uploaded.size and uploaded.size > MAX_IMAGE_SIZE_BYTES:
            raise forms.ValidationError('Image file size must be 5 MB or less.')
    return uploaded


class BaseStyledForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field, forms.ImageField):
                field.validators.append(validate_image_upload)
            if not isinstance(field.widget, (forms.CheckboxInput, forms.FileInput, forms.HiddenInput)):
                field.widget.attrs.setdefault('placeholder', field.label)


class ProductForm(BaseStyledForm):
    class Meta:
        model = Product
        fields = ('name', 'category', 'brand', 'image', 'description', 'price', 'old_price',
                  'stock', 'rating', 'reviews_count', 'badge', 'is_featured',
                  'low_stock_threshold')
        widgets = {
            'description': forms.Textarea(attrs={'rows': 4}),
        }


class CategoryForm(BaseStyledForm):
    class Meta:
        model = Category
        fields = ('name', 'image')

class BrandForm(BaseStyledForm):
    class Meta:
        model = Brand
        fields = ('name', 'country', 'logo')

class ServiceForm(BaseStyledForm):
    class Meta:
        model = Service
        fields = ('name', 'icon', 'price', 'duration', 'description', 'image', 'is_active')
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}


class WorkerForm(BaseStyledForm):
    class Meta:
        model = Worker
        fields = ('name', 'photo', 'position', 'specialization', 'experience_years',
                  'phone', 'is_active')


class ReviewForm(BaseStyledForm):
    class Meta:
        model = Review
        fields = ('customer_name', 'photo', 'rating', 'text', 'is_active')
        widgets = {'text': forms.Textarea(attrs={'rows': 3})}


class OfferForm(BaseStyledForm):
    class Meta:
        model = Offer
        fields = ('title', 'description', 'discount_percent', 'image',
                  'start_date', 'end_date', 'is_active', 'categories')
        widgets = {
            'start_date': forms.DateInput(attrs={'type': 'date'}),
            'end_date': forms.DateInput(attrs={'type': 'date'}),
            'description': forms.Textarea(attrs={'rows': 3}),
            'categories': forms.CheckboxSelectMultiple,
        }

    def clean_discount_percent(self):
        val = self.cleaned_data.get('discount_percent')
        if val is None or val < 1 or val > 100:
            raise forms.ValidationError('Discount must be between 1% and 100%.')
        return val

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('start_date'), cleaned.get('end_date')
        if start and end and end < start:
            raise forms.ValidationError('End date must be on or after the start date.')
        return cleaned


WEEKDAY_CHOICES = ((0, 'Monday'), (1, 'Tuesday'), (2, 'Wednesday'), (3, 'Thursday'),
                   (4, 'Friday'), (5, 'Saturday'), (6, 'Sunday'))

DURATION_CHOICES = ((30, '30 minutes'), (45, '45 minutes'), (60, '1 hour'),
                    (90, '90 minutes'), (120, '2 hours'), (180, '3 hours'))


def _bd_time_choices(step_minutes=30):
    """Dropdown of times from 6:00 AM to 11:30 PM — Bangladeshi 12-hour style."""
    choices = []
    minutes = 6 * 60
    end = 23 * 60 + 30
    while minutes <= end:
        h, m = divmod(minutes, 60)
        t = _dt.time(h, m)
        label = t.strftime('%I:%M %p').lstrip('0')   # "9:00 AM", "12:30 PM", "6:00 PM"
        choices.append((t.isoformat(), label))
        minutes += step_minutes
    return choices


class SiteSettingsForm(BaseStyledForm):
    """Business info only — slot controls live on the Slot Management page."""

    class Meta:
        model = SiteSettings
        fields = ('business_name', 'email', 'phone', 'address', 'opening_hours',
                  'map_latitude', 'map_longitude','whatsapp_number')


class SlotSettingsForm(BaseStyledForm):
    """Slot controls in plain language — everything manager-controlled, nothing hardcoded."""
    total_tables = forms.IntegerField(
        label='How many bikes can we service at the same time?',
        min_value=1, max_value=50, initial=4,
        help_text='Each bike gets its own service spot for the whole service — when all spots '
                  'are busy, that time shows as fully booked. Change this any time as your '
                  'workshop grows.')
    service_duration_minutes = forms.TypedChoiceField(
        label='How long does one service take?',
        choices=DURATION_CHOICES, coerce=int, initial=120,
        help_text='A spot stays busy for this whole time — it frees up automatically when '
                  'you mark the booking Completed')
    slot_interval_minutes = forms.TypedChoiceField(
        label='How often can new bookings start?',
        choices=((30, 'Every 30 minutes'), (45, 'Every 45 minutes'), (60, 'Every hour'),
                 (90, 'Every 90 minutes'), (120, 'Every 2 hours')),
        coerce=int, initial=60,
        help_text='Shorter = more starting times in a day')
    open_time = forms.TypedChoiceField(
        label='Workshop opens at',
        choices=_bd_time_choices(),
        coerce=lambda v: _dt.datetime.strptime(v, '%H:%M:%S').time(),
        initial='09:00:00',
        help_text='First booking slot of the day')
    close_time = forms.TypedChoiceField(
        label='Workshop closes at',
        choices=_bd_time_choices(),
        coerce=lambda v: _dt.datetime.strptime(v, '%H:%M:%S').time(),
        initial='18:00:00',
        help_text='The last service must finish before this time')
    closed_day_choices = forms.MultipleChoiceField(
        label='Days we are closed', required=False,
        choices=WEEKDAY_CHOICES, widget=forms.CheckboxSelectMultiple,
        help_text='Customers will not be offered these days')

    class Meta:
        model = SiteSettings
        fields = ('total_tables', 'service_duration_minutes', 'slot_interval_minutes',
                  'open_time', 'close_time')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.initial['closed_day_choices'] = [
                d for d in self.instance.closed_days.split(',') if d.strip()]

    def clean(self):
        cleaned = super().clean()
        opens, closes = cleaned.get('open_time'), cleaned.get('close_time')
        if opens and closes and closes <= opens:
            self.add_error('close_time',
                'Closing time must be AFTER the opening time (e.g. opens 9:00 AM, '
                'closes 6:00 PM). A closing time before opening makes every day look closed.')
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.closed_days = ','.join(self.cleaned_data.get('closed_day_choices') or [])
        if commit:
            instance.save()
        return instance

# ---------------- Public forms ----------------

class HoneypotMixin(forms.Form):
    """Anti-spam: bots fill every field they can see — humans never see this one."""
    honeypot = forms.CharField(
        required=False, label='Leave this field empty',
        widget=forms.HiddenInput(attrs={'tabindex': '-1', 'autocomplete': 'off'}))

    def _check_honeypot(self, cleaned):
        if cleaned.get('honeypot'):
            raise forms.ValidationError('Submission blocked — spam protection triggered.')
        return cleaned


class BookingForm(HoneypotMixin, forms.ModelForm):
    class Meta:
        model = ServiceBooking
        fields = ('name', 'email', 'phone', 'bike_brand', 'bike_model',
                  'registration_number', 'service', 'booking_date', 'booking_time', 'message')
        widgets = {
            'booking_date': forms.HiddenInput(),   # set by the day chips
            'booking_time': forms.HiddenInput(),   # set by the slot radios
            'message': forms.Textarea(attrs={'rows': 3, 'placeholder':
                                             'Anything we should know about your bike? (optional)'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ('name', 'email', 'phone', 'bike_brand', 'bike_model', 'registration_number'):
            self.fields[name].widget.attrs.setdefault(
                'placeholder', {'name': 'Full name', 'email': 'you@email.com',
                                'phone': 'Phone number'}.get(name, self.fields[name].label))
        self.fields['service'].required = True   # customer must pick a service
        self.fields['service'].empty_label = 'Select a service'

    def clean(self):
        cleaned = super().clean()
        self._check_honeypot(cleaned)
        day, tm = cleaned.get('booking_date'), cleaned.get('booking_time')
        if day and tm:
            now_local = timezone.localtime()
            today = now_local.date()
            if day < today or day > today + timedelta(days=6):
                raise forms.ValidationError('Please pick a slot within the next 7 days.')
            start = datetime.combine(day, tm)
            if day == today and start <= now_local.replace(tzinfo=None):
                raise forms.ValidationError('That time slot has already passed — please pick a later time.')
            cfg = SiteSettings.load()
            dur = timedelta(minutes=max(15, cfg.service_duration_minutes or 120))
            end = start + dur
            # The service must fit inside workshop hours
            if start < datetime.combine(day, cfg.open_time) or end > datetime.combine(day, cfg.close_time):
                raise forms.ValidationError(
                    'The service would finish after closing time — pick an earlier slot.')
            if str(day.weekday()) in [d.strip() for d in cfg.closed_days.split(',') if d.strip()]:
                raise forms.ValidationError('We are closed that day — please pick another day.')
            if SlotBlock.objects.filter(date=day, time=tm).exists():
                raise forms.ValidationError('That time is not available — please pick another slot.')
            # Server-side spot-overlap re-check: the UI can be stale, THIS is what
            # actually prevents overbooking. A spot is busy for the whole service.
            overlapping = 0
            for b in (ServiceBooking.objects.filter(booking_date=day)
                      .exclude(status__in=('cancelled', 'rejected', 'completed'))
                      .values_list('booking_time', flat=True)):
                bs = datetime.combine(day, b)
                be = bs + dur
                if bs < end and be > start:
                    overlapping += 1
            if overlapping >= max(1, cfg.total_tables):
                raise forms.ValidationError(
                    'All spots are booked for that time — please pick another slot or day.')
        return cleaned


class CheckoutForm(forms.Form):
    name = forms.CharField(
        max_length=150, label='Full Name',
        widget=forms.TextInput(attrs={'placeholder': 'e.g. Rakib Hasan',
                                      'autocomplete': 'name'}))
    email = forms.EmailField(
        label='Email',
        widget=forms.EmailInput(attrs={'placeholder': 'you@email.com',
                                       'autocomplete': 'email'}))
    phone = forms.CharField(
        max_length=30, label='Phone',
        widget=forms.TextInput(attrs={'placeholder': '+880 1XXX-XXXXXX',
                                      'autocomplete': 'tel'}))
    address = forms.CharField(
        label='Delivery Address',
        widget=forms.Textarea(attrs={'rows': 3,
                                     'placeholder': 'House / road / area, city'}))


class ContactForm(HoneypotMixin, forms.Form):
    name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={'placeholder': 'Your full name'}))
    message = forms.CharField(
        widget=forms.Textarea(attrs={'rows': 5, 'placeholder': 'How can we help?'}))

    def clean(self):
        return self._check_honeypot(super().clean())