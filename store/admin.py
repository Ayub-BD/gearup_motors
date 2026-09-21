from django.contrib import admin

from .models import (Category, Customer, DailyRevenue, Offer, Order, OrderItem,
                     Product, Review, Service, ServiceBooking, SiteSettings, Worker)

admin.site.register(Category)
admin.site.register(Product)
admin.site.register(Service)
admin.site.register(Customer)
admin.site.register(Order)
admin.site.register(OrderItem)
admin.site.register(ServiceBooking)
admin.site.register(Worker)
admin.site.register(Review)
admin.site.register(Offer)
admin.site.register(DailyRevenue)
admin.site.register(SiteSettings)