from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from .serializers import PlanSerializer, SubscriptionSerializer

PAYMENTS_TAG = ['Payments']

# Get Plans List Schema
get_plan_list_schema = swagger_auto_schema(
    method='get',
    tags=PAYMENTS_TAG,
    responses={
        200: openapi.Response(
            description='List of available subscription plans',
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'plans': openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Items(type=openapi.TYPE_OBJECT)
                    )
                }
            )
        ),
        500: 'Internal Server Error'
    }
)

# Get Subscription Schema
get_subscription_schema = swagger_auto_schema(
    method='get',
    tags=PAYMENTS_TAG,
    responses={
        200: openapi.Response(
            description='Current subscription details for the authenticated user',
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'subscription': openapi.Schema(type=openapi.TYPE_OBJECT)
                }
            )
        ),
        404: 'No active subscription found',
        500: 'Internal Server Error'
    }
)

# Create Plan Schema
create_plan_schema = swagger_auto_schema(
    method='post',
    tags=PAYMENTS_TAG,
    request_body=PlanSerializer,
    responses={
        201: PlanSerializer,
        400: 'Bad Request',
        403: 'Permission denied - Admin only'
    }
)

# Update Plan Schema
update_plan_schema = swagger_auto_schema(
    method='put',
    tags=PAYMENTS_TAG,
    request_body=PlanSerializer,
    responses={
        200: PlanSerializer,
        400: 'Bad Request',
        403: 'Permission denied - Admin only',
        404: 'Plan not found'
    }
)

# Delete Plan Schema
delete_plan_schema = swagger_auto_schema(
    method='delete',
    tags=PAYMENTS_TAG,
    responses={
        204: 'Plan deleted successfully',
        403: 'Permission denied - Admin only',
        404: 'Plan not found'
    }
)

# Create Stripe Checkout Session Schema
create_checkout_session_schema = swagger_auto_schema(
    tags=PAYMENTS_TAG,
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['plan_id', 'duration_type'],
        properties={
            'plan_id': openapi.Schema(type=openapi.TYPE_INTEGER, description='ID of the subscription plan'),
            'duration_type': openapi.Schema(
                type=openapi.TYPE_STRING,
                enum=['monthly', 'yearly'],
                description='Subscription duration'
            ),
            'auto_renew': openapi.Schema(
                type=openapi.TYPE_BOOLEAN,
                description='Enable auto-renew (default: true)',
                default=True
            ),
        }
    ),
    responses={
        200: openapi.Response(
            description='Stripe checkout session created successfully',
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'sessionId': openapi.Schema(type=openapi.TYPE_STRING),
                    'checkout_url': openapi.Schema(type=openapi.TYPE_STRING),
                }
            )
        ),
        400: 'Bad Request - Invalid plan or duration type',
        404: 'Plan not found'
    }
)

# Toggle Auto-Renew Schema
toggle_auto_renew_schema = swagger_auto_schema(
    tags=PAYMENTS_TAG,
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['auto_renew'],
        properties={
            'auto_renew': openapi.Schema(type=openapi.TYPE_BOOLEAN, description='Enable or disable auto-renew'),
        }
    ),
    responses={
        200: openapi.Response(
            description='Auto-renew setting updated successfully',
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'message': openapi.Schema(type=openapi.TYPE_STRING),
                    'auto_renew': openapi.Schema(type=openapi.TYPE_BOOLEAN),
                }
            )
        ),
        400: 'Bad Request - No active subscription or error updating Stripe'
    }
)

# Stripe Webhook Schema (for documentation)
stripe_webhook_schema = swagger_auto_schema(
    method='post',
    tags=PAYMENTS_TAG,
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        properties={
            'type': openapi.Schema(
                type=openapi.TYPE_STRING,
                description='Stripe event type (e.g., checkout.session.completed)'
            ),
            'data': openapi.Schema(
                type=openapi.TYPE_OBJECT,
                description='Event data object'
            ),
        }
    ),
    responses={
        200: openapi.Response(
            description='Webhook processed successfully',
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'status': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        ),
        400: 'Bad Request - Invalid webhook signature or payload'
    }
)

delete_subscription_schema = swagger_auto_schema(
    tags=PAYMENTS_TAG,
    responses={
        200: openapi.Response(
            description='Subscription cancelled successfully',
            schema=openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'message': openapi.Schema(type=openapi.TYPE_STRING)
                }
            )
        ),
        400: 'Bad Request - No active subscription or error updating Stripe'
    }
)