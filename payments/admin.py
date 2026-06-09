from django.contrib import admin
from .models import SubscriptionPlan, Subscription, Description, SubscriptionHistory, Refund

admin.site.register(SubscriptionPlan)
admin.site.register(Subscription)
admin.site.register(Description)
admin.site.register(Refund)
admin.site.register(SubscriptionHistory)