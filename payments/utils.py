from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.conf import settings

from payments.models import SubscriptionHistory
import os




# Unified email sender for subscription, renewal, and cancellation
# Usage:
# send_invoice_email(user, context, type='subscription')
# type can be 'subscription', 'renewal', or 'cancellation'
def send_invoice_email(user, context, type='subscription'):
    """
    Send invoice or notification emails for subscription, renewal, or cancellation.
    type: 'subscription', 'renewal', or 'cancellation'
    """
    try:
        # Dynamically select template based on type
        # e.g., type='subscription' -> subscription.html, type='renewal' -> renewal.html
        template_name = f"{type}_invoice.html"
        try:
            html_content = render_to_string(template_name, context)
        except Exception:
            # Fallback to subscription_invoice.html if template not found
            if template_name != 'subscription_invoice.html':
                html_content = render_to_string('subscription_invoice.html', context)
            else:
                raise

        # Dynamic subject, fallback to default
        subject = context.get('subject') or f"{type.capitalize()} Invoice – {context.get('company_name', 'Parent Bridge')}"

        email = EmailMultiAlternatives(
            subject=subject,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[user.email],
        )
        email.attach_alternative(html_content, "text/html")
        email.send()
        print(f"{type.capitalize()} email sent to {user.email}")
        return 1
    except Exception as e:
        print(f"Error sending {type} email: {str(e)}")
        return 0


def send_renewal_reminder_email(user, context):
    """Send renewal reminder using renew_remender.html template."""
    try:
        html_content = render_to_string("renew_remender.html", context)

        subject = f"Renewal Reminder - {context.get('company_name', '')}".strip()

        email = EmailMultiAlternatives(
            subject=subject,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[user.email],
        )
        email.attach_alternative(html_content, "text/html")
        email.send()
        print(f"Renewal reminder sent to {user.email}")
    except Exception as e:
        print(f"Error sending renewal reminder: {str(e)}")



def save_payment_history(subscription):
    
    history = SubscriptionHistory.objects.create(
        user=subscription.user,
        plan=subscription.plan,
        stripe_subscription_id=subscription.stripe_subscription_id,
        payment_intent_id=subscription.payment_intent_id,
        status=subscription.status,
        price=subscription.price,
        duration_days=subscription.duration_days,
        duration_type=subscription.duration_type,
        start_date=subscription.start_date,
        end_date=subscription.end_date,
        is_active=subscription.is_active,
        auto_renew=subscription.auto_renew,
    )
    history.save()
    return history


def expire_subscriptions():
    """
    Expire subscriptions where `end_date <= now()` and currently active premium.
    Sets: is_active=False, status='free', auto_renew=False
    Appends a SubscriptionHistory row for each expiration.
    """
    from django.utils import timezone
    from payments.models import Subscription

    now = timezone.now()
    expiring = Subscription.objects.filter(
        is_active=True,
        status='premium',
        end_date__lte=now
    )

    for sub in expiring:
        # Append history BEFORE state change
        SubscriptionHistory.objects.create(
            user=sub.user,
            plan=sub.plan,
            stripe_subscription_id=sub.stripe_subscription_id,
            payment_intent_id=sub.payment_intent_id,
            status='free',
            price=sub.price,
            duration_days=sub.duration_days,
            duration_type=sub.duration_type,
            start_date=sub.start_date,
            end_date=sub.end_date,
            is_active=False,
            auto_renew=False,
        )

        # Mark expired
        sub.is_active = False
        sub.status = 'free'
        sub.auto_renew = False
        sub.save()

    return expiring.count()

