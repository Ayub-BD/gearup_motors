"""WhatsApp messaging helpers — builds official wa.me click-to-chat links.

No API, no credentials needed: WhatsApp itself opens with the message
pre-composed, and the manager presses Send. If the client later wants
fully-automated sending (WhatsApp Business Cloud API), only this module
needs to change — every call site already has phone + message.
"""
import re
from urllib.parse import quote

from django.utils import timezone

# Bangladeshi mobile pattern: 8801[3-9] + 8 digits
BD_MOBILE = re.compile(r'^8801[3-9]\d{8}$')


def normalize_phone(phone):
    """Convert any local format (01XXX, +8801XXX, 880-1XXX…) to 8801XXXXXXXXX."""
    digits = re.sub(r'\D', '', str(phone or ''))
    if digits.startswith('880'):
        return digits
    if digits.startswith('0'):
        return '880' + digits[1:]
    if len(digits) == 10 and digits.startswith('1'):
        return '880' + digits
    return digits


def phone_is_valid_bd(normalized):
    return bool(BD_MOBILE.match(normalized or ''))


def wa_link(phone, message):
    num = normalize_phone(phone)
    return f'https://wa.me/{num}?text={quote(message)}'


def _taka(value):
    return f'৳{float(value):,.0f}'


ORDER_HEADERS = {
    'pending': '🕒 *ORDER RECEIVED*',
    'confirmed': '✅ *ORDER CONFIRMED*',
    'in_progress': '🔧 *ORDER IN PROGRESS*',
    'ready': '📦 *YOUR ORDER IS READY*',
    'completed': '🎉 *ORDER DELIVERED — THANK YOU!*',
    'cancelled': '❌ *ORDER CANCELLED*',
}

BOOKING_HEADERS = {
    'pending': '🕒 *BOOKING RECEIVED*',
    'confirmed': '✅ *BOOKING CONFIRMED*',
    'rescheduled': '📅 *BOOKING RESCHEDULED*',
    'in_progress': '🔧 *YOUR BIKE IS ON THE LIFT*',
    'ready': '🏍 *YOUR BIKE IS READY FOR PICKUP*',
    'completed': '🎉 *SERVICE COMPLETED — THANK YOU!*',
    'rejected': '❌ *BOOKING DECLINED*',
    'cancelled': '❌ *BOOKING CANCELLED*',
}


def order_message(order):
    odate = timezone.localtime(order.created_at).strftime('%d %b %Y, %I:%M %p')
    L = '━━━━━━━━━━━━━━━━'
    lines = [
        L,
        '🏍 *GEAR UP MOTORS*',
        '_Premium Motorcycle Workshop_',
        L,
        '',
        ORDER_HEADERS.get(order.status, '🔔 *ORDER UPDATE*'),
        '',
        f'*Receipt No:* {order.order_id}',
        f'*Date:* {odate}',
        f'*Type:* {"Online order" if order.source == "online" else "In-store purchase"}',
        '',
        '👤 *Customer*',
        f'Name: {order.customer.name}',
        f'Phone: {order.customer.phone}',
    ]
    if order.status in ('pending', 'confirmed', 'in_progress', 'ready', 'completed'):
        lines += ['', '🛒 *Items*', L]
        for i in order.items.all():
            lines.append(f'▪ {i.product_name}')
            lines.append(f'   {i.quantity} × {_taka(i.price)} = *{_taka(i.line_total)}*')
        lines += [
            L,
            f'Subtotal: {_taka(order.subtotal)}',
            f'Payment: {"Cash on Delivery" if order.source == "online" else "Cash (in-store)"}',
            L,
            f'*TOTAL: {_taka(order.total)}*',
            L,
        ]
        addr = order.address or order.customer.address
        if addr and addr != 'In-store purchase':
            lines += [f'📍 Deliver to: {addr}', '']
    if order.status == 'confirmed':
        lines.append('We are preparing your order now — you will get another message when it is on the way. 🏍')
    if order.status == 'cancelled':
        lines.append('If this is a mistake or you have questions, just reply here.')
    lines += [
        '',
        'Thank you for riding with GEAR UP MOTORS! 🏍',
        '_Keep this message for warranty claims._',
    ]
    return '\n'.join(lines)


def booking_message(booking):
    L = '━━━━━━━━━━━━━━━━'
    lines = [
        L,
        '🏍 *GEAR UP MOTORS*',
        '_Premium Motorcycle Workshop_',
        L,
        '',
        BOOKING_HEADERS.get(booking.status, '🔔 *BOOKING UPDATE*'),
        '',
        f'*Booking ID:* {booking.booking_id}',
        f'*Customer:* {booking.name}',
        f'*Bike:* {booking.bike} ({booking.registration_number})',
        f'*Service:* {booking.service or "General Service"}',
    ]
    if booking.status in ('pending', 'confirmed', 'rescheduled', 'ready'):
        lines += [
            f'*Date:* {booking.booking_date.strftime("%a, %d %b %Y")}',
            f'*Time:* {booking.booking_time.strftime("%I:%M %p").lstrip("0")} – '
            f'{booking.end_time.strftime("%I:%M %p").lstrip("0")}',
        ]
    if booking.status == 'confirmed':
        lines += ['', 'Your spot is reserved. Please arrive 10 minutes early with your bike papers. 🛠']
    if booking.status in ('rejected', 'cancelled'):
        lines += ['', 'Want another slot? Book again on our website or just reply here.']
    lines += [L, '', '— GEAR UP MOTORS Workshop 🏍']
    return '\n'.join(lines)


def booking_message(booking):
    lines = ['🏍 *GEAR UP MOTORS*', '',
             BOOKING_HEADERS.get(booking.status, '🔔 *BOOKING UPDATE*'), '',
             f'*Booking ID:* {booking.booking_id}',
             f'*Customer:* {booking.name}',
             f'*Bike:* {booking.bike} ({booking.registration_number})',
             f'*Service:* {booking.service or "General Service"}']
    if booking.status in ('confirmed', 'rescheduled', 'pending', 'ready'):
        lines += [f'*Date:* {booking.booking_date.strftime("%a, %d %b %Y")}',
                  f'*Time:* {booking.booking_time.strftime("%I:%M %p")}']
    if booking.status == 'confirmed':
        lines += ['', 'Please arrive 10 minutes early with your bike papers. 🛠']
    if booking.status in ('rejected', 'cancelled'):
        lines += ['', 'Want another slot? Book again on our website or just reply here.']
    lines += ['', '— GEAR UP MOTORS Workshop']
    return '\n'.join(lines)