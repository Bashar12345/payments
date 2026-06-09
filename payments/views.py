
from accounts.models import CustomUser

from .utils import send_invoice_email
import stripe
import os
import calendar
from datetime import datetime
from django.utils import timezone

from rest_framework import status
from parentbridge_backend.api.response import ApiResponse
from rest_framework.decorators import APIView
from rest_framework.permissions import IsAuthenticated

from django.shortcuts import get_object_or_404
from dotenv import load_dotenv
load_dotenv()

from accounts.models import ActivityLog
from .models import Refund, Subscription, SubscriptionPlan
from .serializers import (
    RefundSerializer,
    SubscriptionSerializer,
    SubscriptionPlanSerializer,
    CreateAndUpdatePlan
)



stripe.api_key = os.getenv("STRIPE_SECRET_KEY")
endpoint_secret = os.getenv("STRIPE_WEBHOOK_SECRET")


class PlanView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        plans = SubscriptionPlan.objects.all()
        serializer = SubscriptionPlanSerializer(plans, many=True, context={'request': request})
        return ApiResponse.success(message="Subscription plans retrieved successfully", data=serializer.data)

    def post(self, request):
        serializer = CreateAndUpdatePlan(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return ApiResponse.success(message="Subscription plan created successfully", data=serializer.data, status_code=status.HTTP_201_CREATED)
        return ApiResponse.error(message="Failed to create subscription plan", details=serializer.errors, status_code=status.HTTP_400_BAD_REQUEST)
    
    def put(self, request, plan_id):
        plan = get_object_or_404(SubscriptionPlan, id=plan_id)
        serializer = CreateAndUpdatePlan(data=request.data, instance=plan, partial=True)
        if serializer.is_valid():
            serializer.save()
            return ApiResponse.success(message="Subscription plan updated successfully", data=serializer.data)
        return ApiResponse.error(message="Failed to update subscription plan", details=serializer.errors, status_code=status.HTTP_400_BAD_REQUEST)



class CreateCheckoutSessionView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        DOMAIN = os.getenv("DOMAIN", "https://myparentbridge.com")

        plan_id = request.data.get("plan_id")
        plan_duration = request.data.get("plan_duration", "monthly")  # 'monthly' or 'yearly'
        auto_renew = request.data.get("auto_renew", True)
        payment_platform = request.data.get("payment_platform", "stripe")

        user = request.user

        if payment_platform == "stripe":
            try:
                # Prevent multiple active Stripe subscriptions for the same user
                existing = Subscription.objects.filter(
                        user=user,
                        is_active=True,
                        auto_renew=True,
                        status="premium",
                        end_date__gt=timezone.now()
                    ).order_by("-end_date").first()
                if existing and existing.stripe_subscription_id:
                    if existing.provider != "stripe":
                        return ApiResponse.error(message="You already have an active subscription through a different provider. Please manage your subscription through the respective app store.", status_code=status.HTTP_400_BAD_REQUEST)
                    else:
                        return ApiResponse.error(message="You already have an active subscription. Please manage your subscription through the Stripe dashboard.", status_code=status.HTTP_400_BAD_REQUEST)

                plan = SubscriptionPlan.objects.get(id=plan_id)
                
                select_plan_amount = 0
                if plan_duration == "monthly":
                    select_plan_amount = plan.monthly_price
                elif plan_duration == "yearly":
                    select_plan_amount = plan.yearly_price
                else:
                    return ApiResponse.error(message="Invalid plan duration. Must be 'monthly' or 'yearly'.", status_code=status.HTTP_400_BAD_REQUEST)

                unit_amount = int(float(select_plan_amount) * 100)

                session = stripe.checkout.Session.create(
                    payment_method_types=["card"],
                    mode="subscription",
                    line_items=[{
                        "price_data": {
                            "currency": "usd",
                            "unit_amount": unit_amount,
                            "product_data": {
                                "name": plan.name,
                            },
                            "recurring": {
                                "interval": "month" if plan_duration == "monthly" else "year",
                                "interval_count": 1,
                            },
                        },
                        "quantity": 1,
                    }],
                    success_url=f"{DOMAIN}/checkout/success?session_id={{CHECKOUT_SESSION_ID}}",
                    cancel_url=f"{DOMAIN}/checkout/cancel",
                    metadata={
                        "user_id": str(user.id),
                        "user_email": user.email,
                        "user_name": user.first_name if user.first_name else user.email,
                        "plan_id": str(plan.id),
                        "plan_name": plan.name,
                        "plan_duration": plan_duration,
                        "plan_price": str(select_plan_amount),
                    },
                )

                return ApiResponse.success(message="Checkout session created successfully", data={"session_id": session.id, "checkout_url": session.url})
            except SubscriptionPlan.DoesNotExist:
                return ApiResponse.error(message="Subscription plan not found", status_code=status.HTTP_404_NOT_FOUND)
            except Exception as e:
                return ApiResponse.error(message="Failed to create checkout session", details=str(e), status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)
        else:
            return ApiResponse.error(message="Unsupported payment platform", status_code=status.HTTP_400_BAD_REQUEST)
    


class RetrieveCheckoutSessionView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request, *args, **kwargs):
        try:
            session_id = request.query_params.get('session_id')
            if not session_id:
                return ApiResponse.error(message="session_id is required", status_code=status.HTTP_400_BAD_REQUEST)
            session = stripe.checkout.Session.retrieve(session_id)
            return ApiResponse.success(message="Checkout session retrieved successfully", data=dict(session))
        except Exception as e:
            return ApiResponse.error(message="Failed to retrieve checkout session", details=str(e), status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)




class RefundRequestView(APIView):
    """"Handle refund requests from users or admins.
    POST: Create a new refund request.
    GET: List refund requests for the user or all requests for admins.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        subscription_id = request.data.get('subscription_id', None)
        reason = request.data.get('reason', '')
        amount = request.data.get('amount', None)  # dollars
        email = request.data.get('email', None)
        type = request.data.get('type', 'self')  # 'self' or 'admin'
        
        if email and type == 'admin':
            user = request.user  # Fallback to request.user since CustomUser is missing
        else:
            user = request.user
            
        if not subscription_id:
            return ApiResponse.error(message="Subscription ID is required for refund request", status_code=status.HTTP_400_BAD_REQUEST)
        try:
            subscription = Subscription.objects.get(
                id=subscription_id,
                user=user,
                is_active=True,
                end_date__gte=timezone.now()
            )
        except Subscription.DoesNotExist:
            return ApiResponse.error(message="Subscription not found or expired", status_code=status.HTTP_404_NOT_FOUND)
            
        if subscription.provider != 'stripe' and type == 'self':
            return ApiResponse.error(message="Refunds can only be requested for Stripe subscriptions. Please use the respective app store to manage your subscription.", status_code=status.HTTP_400_BAD_REQUEST)
        elif subscription.provider != 'stripe' and type == 'admin':
            return ApiResponse.error(message="Refunds can only be processed for Stripe subscriptions.", status_code=status.HTTP_400_BAD_REQUEST)
        
        if subscription.end_date and subscription.end_date <= timezone.now():
            return ApiResponse.error(message="Cannot request refund for expired subscription", status_code=status.HTTP_400_BAD_REQUEST)
        
        if Refund.objects.filter(subscription=subscription).exists() and type == 'self':
            return ApiResponse.error(message="Refund request already exists for this subscription", status_code=status.HTTP_400_BAD_REQUEST)
        
        refund_request = Refund.objects.create(
            subscription=subscription,
            user=user,
            reason=reason,
            amount=subscription.price if not amount else float(amount),
            status='requested'
        )

        return ApiResponse.success(message="Refund request created successfully", data={"refund_request_id": refund_request.id}, status_code=status.HTTP_201_CREATED)
    
    def get(self, request):
        type = request.GET.get('type', 'all') # 'self' or 'all'
        if type == 'self':
            user = request.user
            refunds = Refund.objects.filter(user=user).order_by('-requested_at')
        else:
            if not request.user.is_staff:
                return ApiResponse.error(message="Insufficient permissions to view all refund requests", status_code=status.HTTP_403_FORBIDDEN)
            refunds = Refund.objects.filter().order_by('-requested_at')
        
        serializer = RefundSerializer(refunds, many=True)
        return ApiResponse.success(message="Refund requests retrieved successfully", data=serializer.data)


class ProcessRefundView(APIView):
    """
    POST/PUT: Approve or reject a refund request and process the refund via Stripe.
    action: 'approve' to process refund, 'reject' to deny refund
    """
    permission_classes = [IsAuthenticated]
    def post(self, request):    
        refund_request_id = request.data.get("refund_request_id")
        action = request.data.get("action")
        amount = request.data.get("amount", None)  # Optional amount for partial refunds
        
        if not action:
            return ApiResponse.error(message="Action is required (approve or reject)", status_code=status.HTTP_400_BAD_REQUEST)
        try:
            refund_request = Refund.objects.get(id=refund_request_id, status="requested")
        except Refund.DoesNotExist:
            return ApiResponse.error(message="Refund request not found or already processed", status_code=status.HTTP_404_NOT_FOUND)
        
        if action == "approve":
            subscription = refund_request.subscription

            if not subscription:
                return ApiResponse.error(message="Associated subscription not found for this refund request", status_code=status.HTTP_404_NOT_FOUND)

            payment_intent_id = subscription.payment_intent_id

            # Fallback: if payment_intent_id missing (subscription-mode checkout), look it up from Stripe
            if not payment_intent_id and subscription.stripe_subscription_id:
                try:
                    invoices = stripe.Invoice.list(
                        subscription=subscription.stripe_subscription_id, limit=5
                    )
                    for inv in invoices.auto_paging_iter():
                        if inv.get("payment_intent"):
                            payment_intent_id = inv["payment_intent"]
                            Subscription.objects.filter(pk=subscription.pk).update(
                                payment_intent_id=payment_intent_id
                            )
                            break
                except Exception:
                    pass

            if not payment_intent_id:
                return ApiResponse.error(message="No payment intent found for this subscription, cannot process refund", status_code=status.HTTP_400_BAD_REQUEST)

            # Process Stripe refund FIRST — update status only on success
            try:
                amount = refund_request.amount if not amount else float(amount)
                refund = stripe.Refund.create(
                    payment_intent=payment_intent_id,
                    amount=int(float(amount) * 100)
                )
            except stripe.InvalidRequestError as e:
                return ApiResponse.error(message=f"Stripe refund error: {str(e)}", status_code=status.HTTP_400_BAD_REQUEST)
            except Exception as e:
                return ApiResponse.error(message=f"Refund error: {str(e)}", status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)

            # Refund succeeded — now update DB
            refund_request.status = "approved"
            refund_request.approved_at = timezone.now()
            refund_request.stripe_refund_id = refund.id
            refund_request.save()

            # Deactivate subscription
            subscription.is_active = False
            subscription.status = "expired"
            subscription.auto_renew = False
            subscription.save(update_fields=["is_active", "status", "auto_renew"])

            ActivityLog.objects.create(
                user=request.user,
                action=f"Refund processed for user {refund_request.user.email}, amount: ${amount}",
                action_type='refund'
            )
            # Notify the user whose refund was approved
            from notifications.utils import send_ws_notification
            send_ws_notification(
                refund_request.user,
                title="Refund Approved",
                message=f"Your refund of ${float(amount):.2f} has been approved and processed.",
            )
            return ApiResponse.success(message="Refund processed successfully", data={"refund_id": refund.id, "amount": float(amount)}, status_code=status.HTTP_200_OK)

    
        elif action == "reject":
            refund_request.status = "rejected"
            refund_request.rejected_at = timezone.now()
            refund_request.rejected_reason = request.data.get("rejected_reason", "")
            refund_request.save()
            
            # Log rejection
            ActivityLog.objects.create(
                user=request.user,
                action=f"Refund request rejected for user {refund_request.user.email}. Reason: {refund_request.rejected_reason}",
                action_type='refund'
            )
            # Notify the user whose refund was rejected
            from notifications.utils import send_ws_notification
            send_ws_notification(
                refund_request.user,
                title="Refund Rejected",
                message=f"Your refund request has been rejected. Reason: {refund_request.rejected_reason or 'No reason provided'}",
            )
            return ApiResponse.success(message="Refund request rejected", status_code=status.HTTP_200_OK)
        
        else:
            return ApiResponse.error(message=f"Invalid action: {action}. Use 'approve' or 'reject'", status_code=status.HTTP_400_BAD_REQUEST)


class SubscriptionHistoryView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request):
        user_id = request.GET.get('user_id', None)  # Optional user_id filter for admins
        if not user_id:
            user = request.user
        elif request.user.is_staff and user_id:
            user = get_object_or_404(CustomUser, id=user_id)
        else:
            return ApiResponse.error(message="User not found or insufficient permissions.", status_code=status.HTTP_404_NOT_FOUND)
        try:
            # RULE: Retrieve active subscription with proper filters
            subscription = Subscription.objects.filter(
                        user=user,
                        is_active=True,
                        status="premium",
                        end_date__gt=timezone.now()
                    ).order_by("-end_date").first() # Get the latest active premium subscription
            
            if not subscription:
                return ApiResponse.error(message="No active subscription found for this user.", status_code=status.HTTP_404_NOT_FOUND)
            
            serializer = SubscriptionSerializer(subscription, context={'request': request})
            return ApiResponse.success(message="Active subscription retrieved successfully", data={"subscription": serializer.data}, status_code=status.HTTP_200_OK)
        except Exception as e:
            return ApiResponse.error(message=f"Error retrieving subscription: {str(e)}", status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)







def get_invoices_by_subscription(subscription_id):
    try:
        invoices = stripe.Invoice.list(subscription=subscription_id)
        return invoices
    except stripe.StripeError as e:
        # Handle Stripe API errors
        print(f"Stripe Error: {e}")
        return None


def get_total_revenue_by_subscription(subscription_id):
    invoices = get_invoices_by_subscription(subscription_id)
    if not invoices:
        return 0  

    total_revenue = 0
    for invoice in invoices.auto_paging_iter():
        if invoice.get("paid", False):  
            total_revenue += invoice.get("price_paid", 0) / 100 

    return total_revenue


class DashboardView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request):
        subscriptions = Subscription.objects.all()
        user_count =subscriptions.count() 
        
        va_form_count = 0  # Placeholder, VaForm model missing
        va_form_submission_app_count = 0  # Placeholder

        total_revenue = 0
        for subscription in subscriptions:
            if subscription.stripe_subscription_id is not None:
                subscription_revenue = get_total_revenue_by_subscription(subscription.stripe_subscription_id)
                total_revenue += subscription_revenue

        # Step 4: Build response
        response = {
            "total_user": user_count,
            "submission_count": va_form_count,
            "complete_rate": va_form_submission_app_count,
            "total_revenue": round(total_revenue, 2),   
        }
        return ApiResponse.success(message="Dashboard calculations completed successfully", data=response, status_code=status.HTTP_200_OK)




class RevenueByYearView(APIView):
    permission_classes = [IsAuthenticated]
    def get(self, request):
        year_param = request.GET.get("year")
        try:
            year = int(year_param) if year_param else datetime.now().year
        except ValueError:
            year = datetime.now().year

        subscriptions = Subscription.objects.all()
        if not subscriptions:
            return ApiResponse.error(message="Failed to fetch subscriptions from Stripe", status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)

        # Use month names
        month_names = [calendar.month_name[m] for m in range(1, 13)]
        monthly_revenue = {month: 0 for month in month_names}

        available_years = set()
        available_years.add(datetime.now().year)

        for subscription in subscriptions:
            if subscription.start_date and subscription.price:
                sub_year = subscription.start_date.year
                sub_month = subscription.start_date.month
                available_years.add(sub_year)
                if sub_year == year:
                    month_name = calendar.month_name[sub_month]
                    monthly_revenue[month_name] += float(subscription.price)

            if subscription.stripe_subscription_id:
                invoices = get_invoices_by_subscription(subscription.stripe_subscription_id)
                if invoices:
                    for invoice in invoices.auto_paging_iter():
                        try:
                            created_ts = invoice.get("created")
                            if created_ts:
                                created_date = datetime.fromtimestamp(created_ts)
                                available_years.add(created_date.year)
                                if created_date.year == year:
                                    month_name = calendar.month_name[created_date.month]
                                    amount_paid = invoice.get("amount_paid") or invoice.get("amount_due") or 0
                                    monthly_revenue[month_name] += (amount_paid / 100.0)
                        except Exception:
                            # Skip any malformed invoice entries but continue processing others
                            continue

        response = {
            "year": year,
            "available_years": sorted(list(available_years)),
            "monthly_revenue": monthly_revenue,
        }
        return ApiResponse.success(message="Yearly revenue calculated successfully", data=response, status_code=status.HTTP_200_OK)







class CancelSubscriptionAutoRenewalView(APIView):
    permission_classes = [IsAuthenticated]
    def post(self, request):
        user = request.user
        # try:
        # Get user's active subscription
        subscription = Subscription.objects.filter(
                    user=user,
                    is_active=True,
                    status="premium",
                    end_date__gt=timezone.now()
                ).order_by("-end_date").first()

        if not subscription:
            return ApiResponse.error(message="No active subscription found", status_code=status.HTTP_404_NOT_FOUND)
        else:
            if subscription.provider != "stripe":
                return ApiResponse.error(message="Website auto-renewal cancellation is only supported for Stripe subscriptions.Please use the respective app store to manage your subscription.", status_code=status.HTTP_400_BAD_REQUEST)
            
        if not subscription.stripe_subscription_id:
            return ApiResponse.error(message="No Stripe subscription ID found", status_code=status.HTTP_400_BAD_REQUEST)
        
        if subscription.auto_renew == False:
            return ApiResponse.error(message="Auto-renewal is already cancelled for this subscription.", status_code=status.HTTP_400_BAD_REQUEST)

        # Cancel subscription in Stripe
        try:
            stripe.Subscription.modify(
                subscription.stripe_subscription_id,
                cancel_at_period_end=True,
                metadata={
                    "user_id": str(user.id),
                    "email": user.email,
                    "plan_id": str(subscription.plan.id) if subscription.plan else "Unknown",
                    "cancelled_at": timezone.now().isoformat(),
                    "plan_name": subscription.plan.name if subscription.plan else "Unknown"
                }
            )
        except stripe.InvalidRequestError as e:
            err_msg = str(e)
            # If subscription is already canceled in Stripe, still update our DB
            if "canceled subscription" in err_msg.lower() or "A canceled subscription" in err_msg:
                pass
            else:
                return ApiResponse.error(message=f"Stripe error: {err_msg}", status_code=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return ApiResponse.error(message=f"Stripe error: {str(e)}", status_code=status.HTTP_400_BAD_REQUEST)

        # Update subscription record to reflect cancellation
        subscription.auto_renew = False
        subscription.save()

        # Log the cancellation
        ActivityLog.objects.create(
            user=user,
            action=f"Subscription auto renewal cancelled for plan {subscription.plan.name if subscription.plan else 'Unknown'}",
            action_type='purchase'
        )

        # Send cancellation email
        context = {
                "user_name": user.name if user.name else user.email,
                "company_name": "ParentBridge",
                "plan_name": subscription.plan.name if subscription.plan else "Plan",
                "start_date": subscription.start_date.date(),
                "end_date": subscription.end_date.date(),
                "support_email": "support@parentbridge.com",
                "year": subscription.end_date.year,
                "subscription": subscription, 
            }
        send_invoice_email(subscription.user, context, type='cancellation')

        return ApiResponse.success(
            message="Subscription auto renewal cancellation scheduled. It will remain active until the end of the current billing period.",
            data={"end_date": subscription.end_date},
            status_code=status.HTTP_200_OK
        )

        # except Exception as e:
        #     print(f"Error cancelling auto renewal subscription: {str(e)}")
        #     return ApiResponse.error(message=str(e), status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)
        