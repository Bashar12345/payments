from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.response import Response
from datetime import datetime, timezone as dt_timezone
from accounts.models import CustomUser
from payments.models import Subscription, SubscriptionPlan
from django.views.decorators.csrf import csrf_exempt


def ms_to_dt(ms):
    if ms <= 0:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=dt_timezone.utc)



@csrf_exempt
@api_view(["POST"])
def iap_webhook(request):
    """
    Handle Apple and Google In-App Purchase webhooks via IAP Provider.
    Verifies and processes subscription events.
    - Apple: INITIAL_PURCHASE, RENEWAL, CANCELLATION, EXPIRATION, REFUND
    - Google: INITIAL_PURCHASE, RENEWAL, CANCELLATION, EXPIRATION, REFUND
    # Steps:
    1. Parse incoming JSON payload.
    2. Identify user and subscription plan.
    3. Create or update Subscription record based on event type.
    4. Send invoice email on successful purchase/renewal.
    5. Handle cancellations, expirations, and refunds appropriately.
    6. Return appropriate HTTP response.
    # Handle both Event type:
        1. INITIAL_PURCHASE / RENEWAL: Activate or renew subscription.
        2. CANCELLATION: Set auto_renew to False.
        3. EXPIRATION: Deactivate subscription.
        4. REFUND: Deactivate subscription and set end_date to now.
    # Return 200 OK if processed successfully, else return error response.
    """
    
    try:
        # Process incoming IAP webhook
        # ===================== PARSE PAYLOAD =====================
        payload = request.data
        event = payload.get("event", {})
        event_id = event.get("id") or event.get("transaction_id")
        event_type = event.get("type")
        store = event.get("store")
        user_id = event.get("app_user_id")
        product_id = event.get("new_product_id") or event.get("product_id")


        # ===================== IGNORE NON-SUBSCRIPTION EVENTS =====================
        if event_type in [None, "TRANSFER", "BILLING_ISSUE", "GRACE_PERIOD", "BILLING_RECOVERED"]:
            return Response({"status": "Ignored"}, status=200)

        # ===================== GET SUBSCRIPTION PLAN =====================
        try:
            plan = SubscriptionPlan.objects.get(apple_product_id=product_id) if store in ["APP_STORE","apple"] else SubscriptionPlan.objects.get(google_product_id=product_id)
        except SubscriptionPlan.DoesNotExist:
            return Response({"error": "Plan not found"}, status=400)
        
        # ===================== EXTRACT COMMON FIELDS =====================
        purchased_at = ms_to_dt(event.get("purchased_at_ms")) or timezone.now()
        days = 30 if plan.duration_type == "monthly" else 180 if plan.duration_type == "half_yearly" else 365
        expires_at = ms_to_dt(event.get("expiration_at_ms")) or (purchased_at + timezone.timedelta(days=days))

        #===================== IDENTIFY USER =====================
        try:
            user = CustomUser.objects.filter(id=user_id).first()
        except CustomUser.DoesNotExist:
            return Response({"error": "User not found"}, status=400)
        
        #==================== CHECK DUPLICATE EVENT ====================
        if event_id and Subscription.objects.filter(user=user, last_event_id=event_id, ).exists():
            return Response({"status": "duplicate"}, status=200)


        #==================== SUBSCRIPTION RECORD ====================
        if store == "APP_STORE" or store == "apple":
            original_tx = event.get("original_transaction_id")
            Subscription.objects.filter(user=user, is_active=True)\
            .update(is_active=False, status="expired", auto_renew=False)
            sub = Subscription.objects.create(
                apple_original_transaction_id=original_tx,
                user=user,
                provider="apple",
                plan=plan,
                status="premium",
            )
            print("APPLE SUBSCRIPTION:", sub)
            sub.save()

        # ================== GOOGLE ==================
        elif store in ["PLAY_STORE", "GOOGLE_PLAY", "google"]:
            original_tx = event.get("original_transaction_id")
            Subscription.objects.filter(user=user, is_active=True)\
            .update(is_active=False, status="expired", auto_renew=False)
            sub = Subscription.objects.create(
                google_purchase_token=original_tx,
                user=user,
                provider="google",
                plan=plan,
                status="premium",
                end_date=expires_at
            )
            sub.save()
        else:
            return Response({"error": "Unknown store"}, status=400)


        # ================== EVENT HANDLERS ==================
        # new purchase or renewal
        if event_type in ["INITIAL_PURCHASE", "RENEWAL", "UNCANCELLATION", "SUBSCRIPTION_EXTENDED", "SUBSCRIPTION_RESTARTED", "INTERACTIVE_RENEWAL", "DID_CHANGE_RENEWAL_PREF", "PRODUCT_CHANGE"]:
        # if event_type in ["INITIAL_PURCHASE", "RENEWAL", "INTERACTIVE_RENEWAL"]:
            sub.status = "premium"
            sub.is_active = True
            sub.auto_renew = True
            sub.end_date = expires_at

        # cancellation
        elif event_type in ["CANCELLATION", "SUBSCRIPTION_PAUSED", "BILLING_ISSUE"]:
            sub.auto_renew = False   
            sub.is_active = True  # keep active until expiration

        # expiration
        elif event_type == "EXPIRATION":
            if expires_at and expires_at < timezone.now():
                sub.status = "expired"
                sub.is_active = False
                sub.auto_renew = False
                sub.end_date = expires_at

        # refund
        elif event_type in ["REFUND", "REFUND_REVERSED", "REVOKE"]:
            sub.status = "refunded"
            sub.is_active = False
            sub.auto_renew = False
            sub.end_date =  timezone.now()

        elif event_type in ["DID_CHANGE_RENEWAL_STATUS"]:
            sub.auto_renew = event.get("auto_renew_status", False)
        

        # ===================== SAVE SUBSCRIPTION =====================
        sub.plan = plan
        sub.price = plan.price
        sub.duration_type = plan.duration_type
        sub.duration_days = (
            30 if plan.duration_type == "monthly"
            else 180 if plan.duration_type == "half_yearly"
            else 365
        )
        sub.last_event_id = event_id
        # sub.environment = event.get("environment")

        # Save platform IDs
        if store == "APP_STORE" or store == "apple":
            sub.apple_receipt = payload.get("receipt")
        else:
            sub.google_order_id = event.get("order_id")
        sub.save()
        print("UPDATED SUBSCRIPTION:", sub)
        return Response({"status": "processed"}, status=200)

    except Exception as e:
        print("IAP ERROR:", str(e))
        return Response({"error": "webhook_failed"}, status=500)