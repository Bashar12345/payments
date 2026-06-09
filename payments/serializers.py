from rest_framework import serializers
from rest_framework import serializers
from .models import Refund, SubscriptionPlan, Description
from .models import Subscription
from django.utils import timezone
from accounts.serializers import UserSerializer




class SubscriptionSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)
    class Meta:
        model = Subscription
        fields = [
            'id', 'user', 'plan', 'status', 'price', 'duration_days', 'duration_type',
            'start_date', 'end_date', 'is_active', 'auto_renew', 'provider', 'environment',
            'stripe_subscription_id', 'payment_intent_id', 'apple_original_transaction_id',
            'apple_receipt', 'google_purchase_token', 'google_order_id', 'invoice',
            'reminder_sent', 'last_event_id', 'created_at', 'updated_at'
        ]


class DescriptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Description
        fields = ['id', 'text', 'created_at']



# Cleaned up SubscriptionPlanSerializer
class SubscriptionPlanSerializer(serializers.ModelSerializer):
    descriptions = DescriptionSerializer(many=True, read_only=True)
    current_subscribed = serializers.SerializerMethodField()
    yearly_discount_percentage = serializers.SerializerMethodField()

    class Meta:
        model = SubscriptionPlan
        fields = ['id', 'name', 'monthly_price', 'yearly_price', 'apple_product_id', 'google_product_id', 'descriptions', 'created_at', 'updated_at', 'current_subscribed', 'yearly_discount_percentage']
        read_only_fields = ['id', 'current_subscribed', 'yearly_discount_percentage', 'created_at', 'updated_at']

    def get_current_subscribed(self, obj):
        user = self.context.get('request').user
        if user.is_authenticated:
            return Subscription.objects.filter(user=user, plan=obj, is_active=True, end_date__gte=timezone.now()).exists()
        return False
    
    def get_yearly_discount_percentage(self, obj):
        if obj.monthly_price > 0 and obj.yearly_price > 0:
            monthly_total = obj.monthly_price * 12
            discount = (monthly_total - obj.yearly_price) / monthly_total * 100
            return round(discount, 2)
        return 0

# Cleaned up CreateAndUpdatePlan
class CreateAndUpdatePlan(serializers.ModelSerializer):
    descriptions = DescriptionSerializer(many=True, required=False)

    class Meta:
        model = SubscriptionPlan
        fields = ['id', 'name', 'monthly_price', 'yearly_price', 'apple_product_id', 'google_product_id', 'descriptions']
        read_only_fields = ['id', 'created_at', 'updated_at']

    def create(self, validated_data):
        descriptions_data = validated_data.pop('descriptions', [])
        plan = SubscriptionPlan.objects.create(**validated_data)
        for desc in descriptions_data:
            Description.objects.create(plan=plan, **desc)
        return plan

    def update(self, instance, validated_data):
        descriptions_data = validated_data.pop('descriptions', [])
        instance.name = validated_data.get('name', instance.name)
        instance.monthly_price = validated_data.get('monthly_price', instance.monthly_price)
        instance.yearly_price = validated_data.get('yearly_price', instance.yearly_price)
        instance.apple_product_id = validated_data.get('apple_product_id', instance.apple_product_id)
        instance.google_product_id = validated_data.get('google_product_id', instance.google_product_id)
        instance.save()
        if descriptions_data is not None:
            instance.descriptions.all().delete()
            for desc in descriptions_data:
                Description.objects.create(plan=instance, **desc)
        return instance

class SubscriptionHistorySerializer(serializers.ModelSerializer):
    duration_type = serializers.SerializerMethodField()
    duration_days = serializers.SerializerMethodField()
    class Meta:
        model = Subscription
        fields = ['id', 'provider', 'stripe_subscription_id', 'payment_intent_id',
                'apple_original_transaction_id', 'apple_receipt', 'google_purchase_token',
                'google_order_id', 'is_active', 'auto_renew', 'status',
                'price', 'duration_days', 'duration_type', 'start_date', 'end_date']

    def get_duration_type(self, obj):
        return obj.duration_type if obj.price > 0 else "free"
    
    def get_duration_days(self, obj):
        return obj.duration_days if obj.price > 0 else 0


class RefundSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)

    class Meta:
        model = Refund
        fields = [
            'id', 'user', 'subscription', 'stripe_refund_id', 'payment_intent_id',
            'reason', 'rejected_reason', 'amount', 'status', 'requested_at',
            'approved_at', 'rejected_at'
        ]
