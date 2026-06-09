import traceback
from datetime import datetime

import stripe
from django.utils import timezone
from django.utils.timezone import make_aware

from accounts.models import ActivityLog
from payments.models import Subscription, SubscriptionPlan
from payments.utils import save_payment_history, send_invoice_email


def get_user_name(user):
    profile = getattr(user, 'user_profile', None)
    return profile.name if profile and profile.name else user.email


def stripe_period_start(stripe_obj):
    """Safely extract current_period_start from a Stripe Subscription dict."""
    items = stripe_obj.get('items', {}).get('data', [])
    if items:
        return items[0].get('current_period_start')
    return (
        stripe_obj.get('current_period_start')
        or stripe_obj.get('start_date')
        or datetime.now().timestamp()
    )


def duration_days(duration_type):
    return 365 if duration_type == "yearly" else 30


def is_duplicate_event(event_id):
    return Subscription.objects.filter(last_event_id=event_id, provider="stripe").exists()


def create_subscription(*, user, plan, stripe_subscription_id, payment_intent_id,
                        duration_type, period_start, period_end, event_id):
    """Deactivate old subscriptions and create a new one with correct dates."""
    days = duration_days(duration_type)
    plan_price = plan.get_price(duration_type) or 0

    Subscription.objects.filter(user=user, is_active=True).update(
        is_active=False, status="expired", auto_renew=False
    )

    subscription = Subscription.objects.create(
        user=user,
        plan=plan,
        provider="stripe",
        stripe_subscription_id=stripe_subscription_id,
        payment_intent_id=payment_intent_id,
        status="premium",
        price=plan_price,
        duration_days=days,
        duration_type=duration_type,
        end_date=period_end,
        last_event_id=event_id,
        is_active=True,
        auto_renew=True,
    )
    # auto_now_add prevents passing start_date on create — fix with update()
    Subscription.objects.filter(pk=subscription.pk).update(start_date=period_start)
    subscription.refresh_from_db()
    return subscription


def renew_subscription(*, old_sub, stripe_subscription_id, payment_intent_id, event_id):
    """Expire old sub and create a renewal row with Stripe-synced dates."""
    old_sub.status = "expired"
    old_sub.is_active = False
    old_sub.auto_renew = False
    old_sub.save(update_fields=["status", "is_active", "auto_renew"])

    old_duration_type = old_sub.duration_type
    old_duration_days = old_sub.duration_days
    old_price = old_sub.plan.get_price(old_duration_type) if old_sub.plan else 0.00

    subscription = Subscription.objects.create(
        user=old_sub.user,
        plan=old_sub.plan,
        provider="stripe",
        stripe_subscription_id=stripe_subscription_id,
        payment_intent_id=payment_intent_id,
        status="premium",
        price=old_price or 0.00,
        duration_days=old_duration_days,
        duration_type=old_duration_type,
        end_date=timezone.now() + timezone.timedelta(days=old_duration_days),
        last_event_id=event_id,
        is_active=True,
        auto_renew=True,
    )

    # Sync exact period dates from Stripe
    try:
        stripe_sub = stripe.Subscription.retrieve(stripe_subscription_id)
        period_start_ts = stripe_period_start(stripe_sub)
        period_start = make_aware(datetime.fromtimestamp(period_start_ts))
        days = duration_days(subscription.duration_type)
        period_end = period_start + timezone.timedelta(days=days)
        Subscription.objects.filter(pk=subscription.pk).update(
            start_date=period_start,
            end_date=period_end,
            duration_days=days,
        )
        subscription.refresh_from_db()
    except Exception:
        traceback.print_exc()

    return subscription


def send_purchase_email(user, subscription, plan, inv):
    send_invoice_email(user, {
        "user_name": get_user_name(user),
        "company_name": "Parent Bridge",
        "invoice_number": inv.number or "N/A",
        "plan_name": plan.name,
        "amount": (inv.amount_paid or 0) / 100,
        "currency": (inv.currency or "usd").upper(),
        "start_date": subscription.start_date.date(),
        "end_date": subscription.end_date.date(),
        "support_email": "support@parentbridge.com",
        "year": datetime.now().year,
        "date": datetime.now().date(),
    }, type='subscription')


def send_renewal_email(subscription, inv):
    send_invoice_email(subscription.user, {
        "user_name": get_user_name(subscription.user),
        "company_name": "Parent Bridge",
        "invoice_number": inv.number or "N/A",
        "plan_name": subscription.plan.name if subscription.plan else "Plan",
        "amount": (inv.amount_paid or 0) / 100,
        "currency": (inv.currency or "usd").upper(),
        "start_date": subscription.start_date.date(),
        "end_date": subscription.end_date.date(),
        "support_email": "support@parentbridge.com",
        "year": datetime.now().year,
        "date": datetime.now().date(),
    }, type='renewal')


def send_refund_email(user, subscription, refund_id):
    send_invoice_email(user, {
        "user_name": get_user_name(user),
        "company_name": "Parent Bridge",
        "invoice_number": refund_id or "N/A",
        "plan_name": subscription.plan.name if subscription.plan else "Plan",
        "amount": "-%.2f" % (subscription.price or 0),
        "currency": "USD",
        "start_date": subscription.start_date.date() if subscription.start_date else "",
        "end_date": subscription.end_date.date() if subscription.end_date else "",
        "support_email": "support@parentbridge.com",
        "year": datetime.now().year,
        "date": datetime.now().date(),
    }, type='cancellation')


def log_activity(user, action, action_type='other'):
    ActivityLog.objects.create(user=user, action=action, action_type=action_type)
