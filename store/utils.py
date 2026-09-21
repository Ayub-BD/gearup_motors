import logging

from django.conf import settings
from django.core.mail import EmailMessage
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)


def send_html_email(subject, to_email, template, context):
    """Render an HTML email template and send it. Never raises in dev."""
    if not to_email:
        return False
    try:
        html = render_to_string(template, context)
        msg = EmailMessage(subject=subject, body=html,
                           from_email=settings.DEFAULT_FROM_EMAIL, to=[to_email])
        msg.content_subtype = 'html'
        msg.send()
        return True
    except Exception as exc:  # console backend / misconfigured SMTP should not break flows
        logger.warning('Email send failed: %s', exc)
        return False