from django import forms
from django.utils import timezone

from .models import (Category, Offer, Product, Review, Service, ServiceBooking,
                     SiteSettings, Worker)


class BaseStyledForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if not isinstance(field.widget, (forms.CheckboxInput, forms.FileInput, forms.HiddenInput)):
                field.widget.attrs.setdefault('placeholder', field.label)


class ProductForm(BaseStyledForm):
    class Meta:
        model = Product
        fields = ('name', 'category', 'image', 'description', 'price', 'old_price',
                  'stock', 'rating', 'reviews_count', 'badge', 'is_featured',
                  'low_stock_threshold')
        widgets = {
            'description': forms.Textarea(attrs={'rows': 4}),
        }


class CategoryForm(BaseStyledForm):
    class Meta:
        model = Category
        fields = ('name', 'image')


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

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('start_date'), cleaned.get('end_date')
        if start and end and end < start:
            raise forms.ValidationError('End date must be on or after the start date.')
        return cleaned


class SiteSettingsForm(BaseStyledForm):
    class Meta:
        model = SiteSettings
        fields = ('business_name', 'email', 'phone', 'address', 'opening_hours')


# ---------------- Public forms ----------------

class BookingForm(forms.ModelForm):
    class Meta:
        model = ServiceBooking
        fields = ('name', 'email', 'phone', 'bike_brand', 'bike_model',
                  'registration_number', 'service', 'booking_date', 'booking_time', 'message')
        widgets = {
            'booking_date': forms.DateInput(attrs={'type': 'date'}),
            'booking_time': forms.TimeInput(attrs={'type': 'time'}),
            'message': forms.Textarea(attrs={'rows': 3, 'placeholder':
                                             'Anything we should know about your bike? (optional)'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ('name', 'email', 'phone', 'bike_brand', 'bike_model', 'registration_number'):
            self.fields[name].widget.attrs.setdefault(
                'placeholder', {'name': 'Full name', 'email': 'you@email.com',
                                'phone': 'Phone number'}.get(name, self.fields[name].label))
        self.fields['service'].empty_label = 'Select a service'

    def clean_booking_date(self):
        d = self.cleaned_data['booking_date']
        if d < timezone.localdate():
            raise forms.ValidationError('Please pick today or a future date.')
        return d


class CheckoutForm(forms.Form):
    name = forms.CharField(
        max_length=150,
        label='Full Name',
        widget=forms.TextInput(attrs={
            'placeholder': 'e.g. Rakib Hasan',
            'autocomplete': 'name'}))
    email = forms.EmailField(
        label='Email',
        widget=forms.EmailInput(attrs={
            'placeholder': 'you@email.com',
            'autocomplete': 'email'}))
    phone = forms.CharField(
        max_length=30,
        label='Phone',
        widget=forms.TextInput(attrs={
            'placeholder': '+880 1XXX-XXXXXX',
            'autocomplete': 'tel'}))
    address = forms.CharField(
        label='Delivery Address',
        widget=forms.Textarea(attrs={
            'rows': 3,
            'placeholder': 'House / road / area, city'}))


class ContactForm(forms.Form):
    name = forms.CharField(max_length=150)
    email = forms.EmailField()
    message = forms.CharField(widget=forms.Textarea(attrs={'rows': 5}))