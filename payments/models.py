from django.db import models
from django.conf import settings
from django.core.cache import cache


# Subscription Plan Model
class SubscriptionPlan(models.Model):
    name = models.CharField(max_length=50, unique=True)
    monthly_price = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)  # Changed to DecimalField
    yearly_price = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)  # Changed to DecimalField
    # Apple / Google product IDs
    apple_product_id = models.CharField(max_length=255, blank=True, null=True)
    google_product_id = models.CharField(max_length=255, blank=True, null=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    def get_price(self, duration_type):
        if duration_type == "yearly":
            return self.yearly_price
        return self.monthly_price

    def get_duration_days(self, duration_type):
        return 365 if duration_type == "yearly" else 30

# Description Model
class Description(models.Model):
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.CASCADE, related_name="descriptions", null=True, blank=True)  # ForeignKey to SubscriptionPlan
    text = models.CharField(max_length=500,)  # The actual description text
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.text[:50]  # Return a preview of the description text


# Subscription Model
class Subscription(models.Model):
    """
    [Checkout completed OK]
      ↓ sets premium/active + dates from Stripe
    [Active / premium]
      ↓ invoice.payment_succeeded (renew)
      (refresh dates, stays active)
      ↓ customer.subscription.updated
         - active → stay active
         - cancel_at_period_end → auto_renew False, stays active until end
         - canceled/unpaid/past_due → deactivate
      ↓ charge.refunded → deactivate
      ↓ customer.subscription.deleted → deactivate
    """
    DURATION_CHOICES = [
        ('monthly', 'Monthly'),
        ('yearly', 'Yearly'),
    ]

    STATUS_CHOICES = [
        ('free', 'Free'),
        ('premium', 'Premium'),
        ('canceled', 'Canceled'),
        ("expired", "Expired"),
        ("refunded", "Refunded"),
        ("paused", "Paused"),
        ("trial", "Trial"),
        ("incomplete", "Incomplete")
    ]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='subscriptions')
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.CASCADE, related_name='subscriptions', blank=True, null=True)  # Link to SubscriptionPlan model
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='free')  # Free or Premium status
    price = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    duration_days = models.PositiveIntegerField(default=30)  # default 1 month
    duration_type = models.CharField(max_length=15, choices=DURATION_CHOICES, default='monthly')
    start_date = models.DateTimeField(auto_now_add=True)
    end_date = models.DateTimeField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    auto_renew = models.BooleanField(default=False)

     # Payment provider
    PROVIDER_CHOICES = [
        ("stripe", "Stripe"),
        ("apple", "Apple"),
        ("google", "Google"),
    ]
    provider = models.CharField(max_length=10, choices=PROVIDER_CHOICES, default="stripe", db_index=True)
    environment = models.CharField(max_length=50, blank=True, null=True)

    # Stripe
    stripe_subscription_id = models.CharField(max_length=255, blank=True, null=True, db_index=True)
    payment_intent_id = models.CharField(max_length=255, blank=True, null=True, db_index=True)

    # Apple
    apple_original_transaction_id = models.CharField(max_length=255, blank=True, null=True, db_index=True)
    apple_receipt = models.TextField(blank=True, null=True)

    # Google
    google_purchase_token = models.CharField(max_length=255, blank=True, null=True, db_index=True)
    google_order_id = models.CharField(max_length=255, blank=True, null=True)

    invoice = models.FileField(upload_to='invoices/', blank=True, null=True)
    reminder_sent = models.JSONField(default=list, blank=True)  # To track sent reminders
    last_event_id = models.CharField(max_length=100, null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        cache.delete('admin_management_total_users_list')

    def __str__(self):
        return f"{self.user.email} -  ({self.status.capitalize()}) - End Date: {self.end_date.strftime('%Y-%m-%d') if self.end_date else 'N/A'}"


class Refund(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='refunds')
    subscription = models.ForeignKey(Subscription, on_delete=models.CASCADE, related_name='refunds')
    stripe_refund_id = models.CharField(max_length=255, blank=True, null=True, db_index=True)  # Stripe refund ID - indexed for performance
    payment_intent_id = models.CharField(max_length=255, blank=True, null=True, db_index=True)  # Stripe payment intent ID - indexed for performance
    reason = models.TextField(blank=True, null=True)
    rejected_reason = models.TextField(blank=True, null=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    status = models.CharField(max_length=20, choices=[('requested', 'Requested'), ('refunded', 'Refunded'), ('approved', 'Approved'), ('rejected', 'Rejected')], default='requested')
    requested_at = models.DateTimeField(auto_now_add=True)
    approved_at = models.DateTimeField(blank=True, null=True)
    rejected_at = models.DateTimeField(blank=True, null=True)

    def __str__(self):
        return f"Refund for {self.subscription.user.email} - Amount: {self.amount} - Status: {self.status.capitalize()}"
    
class SubscriptionHistory(models.Model):
    STATUS_CHOICES = [
        ('free', 'Free'),
        ('premium', 'Premium'),
    ]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='subscription_history')
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.CASCADE, related_name='subscription_history', blank=True, null=True)  # Link to SubscriptionPlan model
    stripe_subscription_id = models.CharField(max_length=255, blank=True, null=True)  # Stripe subscription ID
    payment_intent_id = models.CharField(max_length=255, blank=True, null=True)  # Stripe payment intent ID
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='free')  # Free or Premium status
    price = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    duration_days = models.PositiveIntegerField(default=30)  # default 1 month
    duration_type = models.CharField(max_length=15, choices=Subscription.DURATION_CHOICES, default='monthly')
    start_date = models.DateTimeField(auto_now_add=True)
    end_date = models.DateTimeField(blank=True, null=True)
    is_active = models.BooleanField(default=True)
    auto_renew = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
