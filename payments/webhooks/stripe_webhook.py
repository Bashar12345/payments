
import os
import traceback

import stripe
from django.core.cache import cache
from django.db import models
from django.utils import timezone
from django.utils.timezone import make_aware
from datetime import datetime
from django.views.decorators.csrf import csrf_exempt
from dotenv import load_dotenv
from rest_framework.decorators import api_view, permission_classes, renderer_classes
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from twisted import logger

from accounts.models import CustomUser
from payments.models import Refund, Subscription, SubscriptionPlan
from payments.webhooks.helpers import (
    create_subscription,
    duration_days,
    is_duplicate_event,
    log_activity,
    renew_subscription,
    send_purchase_email,
    send_refund_email,
    send_renewal_email,
    stripe_period_start,
)
from payments.utils import save_payment_history

load_dotenv()

stripe.api_key = os.getenv("STRIPE_SECRET_KEY")
endpoint_secret = os.getenv("STRIPE_SUBSCRIPTION_WEBHOOK_SECRET")

OK = Response({"status": "success"}, status=200)
DUPLICATE = Response({"status": "duplicate"}, status=200)


@csrf_exempt
@api_view(['POST'])
@permission_classes([AllowAny])
@renderer_classes([JSONRenderer])
def stripe_webhook(request):
    payload = request.body
    sig_header = request.META.get("HTTP_STRIPE_SIGNATURE")

    if not sig_header:
        return OK

    try:
        event = stripe.Webhook.construct_event(payload, sig_header, endpoint_secret)
    except Exception:
        return OK

    event_type = event.get("type")
    event_id = event.get("id")

    try:
        # ── 1. New subscription purchase ─────────────────────────────────────
        if event_type == "checkout.session.completed":
            session = event["data"]["object"]

            if session.get("mode") != "subscription":
                return OK

            stripe_subscription_id = session.get("subscription")
            metadata = session.get("metadata", {})
            user_id = metadata.get("user_id")
            plan_id = metadata.get("plan_id")

            if not user_id or not stripe_subscription_id:
                return OK

            if is_duplicate_event(event_id):
                return DUPLICATE

            try:
                user = CustomUser.objects.get(id=user_id)
            except CustomUser.DoesNotExist:
                return OK

            try:
                plan = SubscriptionPlan.objects.get(id=plan_id)
            except SubscriptionPlan.DoesNotExist:
                return OK

            try:
                stripe_sub = stripe.Subscription.retrieve(
                    stripe_subscription_id,
                    expand=["latest_invoice"]
                )
                period_start_ts = stripe_period_start(stripe_sub)
            except Exception:
                traceback.print_exc()
                return OK

            inv = stripe_sub.get("latest_invoice")

            # invoice.payment_succeeded (billing_reason=subscription_create) fires BEFORE this event
            # and caches the payment_intent_id. Retrieve it here.
            cache_key = f"stripe_pi_{stripe_subscription_id}"
            payment_intent_id = cache.get(cache_key)
            print(f"[WEBHOOK] checkout.session.completed cache payment_intent_id={payment_intent_id!r}")

            # Fallback: try Charge.list if cache missed (e.g. single-shot replay)
            if not payment_intent_id:
                try:
                    inv_id = inv.id if inv and hasattr(inv, "id") else None
                    if inv_id:
                        charges = stripe.Charge.list(invoice=inv_id, limit=1)
                        if charges.data and charges.data[0].payment_intent:
                            pi = charges.data[0].payment_intent
                            payment_intent_id = pi.id if hasattr(pi, "id") else str(pi)
                        print(f"[WEBHOOK] checkout.session.completed Charge.list payment_intent_id={payment_intent_id!r}")
                except Exception:
                    traceback.print_exc()

            duration_type = metadata.get("plan_duration", "monthly")
            days = duration_days(duration_type)
            period_start = make_aware(datetime.fromtimestamp(period_start_ts))
            period_end = period_start + timezone.timedelta(days=days)

            subscription = create_subscription(
                user=user,
                plan=plan,
                stripe_subscription_id=stripe_subscription_id,
                payment_intent_id=payment_intent_id,
                duration_type=duration_type,
                period_start=period_start,
                period_end=period_end,
                event_id=event_id,
            )

            log_activity(user, f"New subscription: {user.email} → {plan.name}", action_type='purchase')

            try:
                from notifications.utils import send_ws_notification
                send_ws_notification(
                    user,
                    title="Subscription Active",
                    message=f"Your {plan.name} subscription is now active. Enjoy ParentBridge!",
                )
            except Exception:
                pass

            try:
                if inv:
                    send_purchase_email(user, subscription, plan, inv)
            except Exception:
                traceback.print_exc()

            try:
                save_payment_history(subscription)
            except Exception:
                traceback.print_exc()

            return OK
        
        # ── Handle invoice.payment.paid to update payment_intent_id for subscriptions created via API or if checkout. ─────────────────────────────────────
        elif event_type == "invoice_payment.paid":
            try:
                logger.info('Handling invoice_payment.paid event')
                invoice_id = event.get("data", {}).get("object", {}).get("invoice")
                payment_intent = event.get("data", {}).get("object", {}).get("payment", {}).get("payment_intent")
                logger.info(f'Payment intent for invoice_payment.paid: {payment_intent}')

                subscription = Subscription.objects.filter(invoice_id=invoice_id, provider="stripe", is_active=True).order_by("-end_date").first()
                subscription.payment_intent_id = payment_intent
                subscription.save()

                logger.info(f'Updated subscription with payment intent: {payment_intent} for invoice: {invoice_id}')
                return Response({"status": "success"}, status=200)
            except Exception as e:
                logger.error(f'Error processing invoice_payment.paid: {e}')
                return Response({"status": "success"}, status=200)

        # ── 2. Renewal payment succeeded ─────────────────────────────────────
        elif event_type == "invoice.payment_succeeded":
            invoice_data = event.get("data", {}).get("object", {})

            billing_reason = invoice_data.get("billing_reason")
            subscription_id = invoice_data.get("subscription")
            payment_intent_id = invoice_data.get("payment_intent")

            if not subscription_id:
                return OK

            # Initial invoice fires BEFORE checkout.session.completed.
            # Cache the payment_intent_id so checkout handler can use it.
            if billing_reason == "subscription_create":
                if payment_intent_id:
                    cache_key = f"stripe_pi_{subscription_id}"
                    cache.set(cache_key, payment_intent_id, timeout=600)  # 10 min TTL
                    print(f"[WEBHOOK] invoice.payment_succeeded cached payment_intent_id={payment_intent_id!r} for sub={subscription_id}")
                    # Also update subscription if it already exists (replay / edge case)
                    Subscription.objects.filter(
                        stripe_subscription_id=subscription_id,
                        provider="stripe",
                    ).filter(
                        models.Q(payment_intent_id__isnull=True) | models.Q(payment_intent_id="")
                    ).update(payment_intent_id=payment_intent_id)
                return OK

            if is_duplicate_event(event_id):
                return DUPLICATE

            old_sub = Subscription.objects.filter(
                stripe_subscription_id=subscription_id, provider="stripe", is_active=True
            ).order_by("-end_date").first()

            if not old_sub:
                return OK

            subscription = renew_subscription(
                old_sub=old_sub,
                stripe_subscription_id=subscription_id,
                payment_intent_id=payment_intent_id,
                event_id=event_id,
            )

            try:
                invoice_id = invoice_data.get("id")
                if invoice_id:
                    inv = stripe.Invoice.retrieve(invoice_id)
                    send_renewal_email(subscription, inv)
            except Exception:
                traceback.print_exc()

            try:
                save_payment_history(subscription)
            except Exception:
                traceback.print_exc()

            log_activity(
                subscription.user,
                f"Subscription renewed: {subscription.plan.name if subscription.plan else 'Plan'}",
            )
            return OK

        # ── 3. Refund ─────────────────────────────────────────────────────────
        elif event_type == "charge.refunded":
            charge = event.get("data", {}).get("object", {})
            payment_intent = charge.get("payment_intent")
            refunds_data = charge.get("refunds", {}).get("data", [])
            refund_id = refunds_data[0].get("id") if refunds_data else None

            if not payment_intent:
                return OK

            if is_duplicate_event(event_id):
                return DUPLICATE

            Refund.objects.filter(payment_intent_id=payment_intent, status="requested").update(
                status="refunded",
                approved_at=timezone.now(),
                stripe_refund_id=refund_id,
            )

            subscription = Subscription.objects.filter(
                payment_intent_id=payment_intent, provider="stripe", is_active=True
            ).order_by("-end_date").first()

            if not subscription:
                return OK

            subscription.is_active = False
            subscription.status = "refunded"
            subscription.auto_renew = False
            subscription.save(update_fields=["is_active", "status", "auto_renew"])

            try:
                send_refund_email(subscription.user, subscription, refund_id)
            except Exception:
                traceback.print_exc()

            return OK

        # ── 4. Subscription updated ───────────────────────────────────────────
        elif event_type == "customer.subscription.updated":
            stripe_sub = event.get("data", {}).get("object", {})
            subscription_id = stripe_sub.get("id")
            cancel_at_period_end = stripe_sub.get("cancel_at_period_end")
            sub_status = stripe_sub.get("status")

            if not subscription_id:
                return OK

            if is_duplicate_event(event_id):
                return DUPLICATE

            subscription = Subscription.objects.filter(
                stripe_subscription_id=subscription_id, provider="stripe", is_active=True
            ).order_by("-end_date").first()

            if not subscription:
                return OK

            period_start = make_aware(datetime.fromtimestamp(stripe_period_start(stripe_sub)))
            Subscription.objects.filter(pk=subscription.pk).update(start_date=period_start)
            subscription.refresh_from_db()

            if cancel_at_period_end:
                subscription.auto_renew = False

            if sub_status == "active":
                subscription.is_active = True
                subscription.status = "premium"
            elif sub_status in ["canceled", "unpaid", "past_due"]:
                subscription.status = "expired"
                subscription.is_active = False

            subscription.save()
            return OK

        # ── 5. Subscription deleted ───────────────────────────────────────────
        elif event_type == "customer.subscription.deleted":
            stripe_sub = event.get("data", {}).get("object", {})
            subscription_id = stripe_sub.get("id")

            if not subscription_id:
                return OK

            subscription = Subscription.objects.filter(
                stripe_subscription_id=subscription_id, provider="stripe", is_active=True
            ).order_by("-end_date").first()

            if not subscription:
                return OK

            subscription.is_active = False
            subscription.status = "expired"
            subscription.auto_renew = False
            subscription.save(update_fields=["is_active", "status", "auto_renew"])
            return OK

        # ── 6. Payment failed ─────────────────────────────────────────────────
        elif event_type == "invoice.payment_failed":
            invoice_data = event.get("data", {}).get("object", {})
            subscription_id = invoice_data.get("subscription")
            attempt_count = invoice_data.get("attempt_count", 0)

            if not subscription_id:
                return OK

            subscription = Subscription.objects.filter(
                stripe_subscription_id=subscription_id, provider="stripe", is_active=True
            ).order_by("-end_date").first()

            if subscription:
                log_activity(
                    subscription.user,
                    f"Payment failed for {subscription_id}, attempt #{attempt_count}",
                )

            return OK

    except Exception:
        traceback.print_exc()

    return OK


