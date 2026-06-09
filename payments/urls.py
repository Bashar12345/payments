from django.urls import path

from payments.webhooks.stripe_webhook import stripe_webhook
from payments.webhooks.iap_webhook import iap_webhook
from .views import (
	PlanView,
	CreateCheckoutSessionView,
	RetrieveCheckoutSessionView,
	CancelSubscriptionAutoRenewalView,
	RefundRequestView,
	ProcessRefundView,
	SubscriptionHistoryView,
)



urlpatterns = [
    # Subscription Plans
    path('plan/', PlanView.as_view(), name='subscription_plans'),
	path('plan/<int:plan_id>/', PlanView.as_view(), name='subscription_plan_update'),
    path('checkout-session/', CreateCheckoutSessionView.as_view(), name='create_checkout_session'),
	path('checkout-session/retrieve/', RetrieveCheckoutSessionView.as_view(), name='retrieve_checkout_session'),
	path('subscription/cancel/', CancelSubscriptionAutoRenewalView.as_view(), name='cancel_auto_renewal'),
	path('subscription/refund/', RefundRequestView.as_view(), name='refund_request'),
	path('subscription/refund/process/', ProcessRefundView.as_view(), name='process_refund'),
	path('subscription/history/', SubscriptionHistoryView.as_view(), name='subscription_history'),
    
	#webhook endpoints 
    path('webhook/stripe/', stripe_webhook, name='stripe_webhook'),
	path('webhook/iap/', iap_webhook, name='iap_webhook')
]