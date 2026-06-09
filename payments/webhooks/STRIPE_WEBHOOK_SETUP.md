# Stripe Webhook Setup Guide

## Step 1 — Go to Stripe Dashboard

1. Navigate to [https://dashboard.stripe.com/webhooks](https://dashboard.stripe.com/webhooks)
2. Click **"Add endpoint"**

---

## Step 2 — Enter Endpoint URL

```
https://your-domain.com/api/payments/webhook/stripe/
```

> For local testing, use your ngrok URL:
> ```
> https://xxxx-xx-xx-xx-xx.ngrok-free.app/api/payments/webhook/stripe/
> ```

---

## Step 3 — Select These Events ✅

Select the following **6 events** in the Stripe Dashboard:

| # | Event Name | Triggered When |
|---|-----------|---------------|
| 1 | `checkout.session.completed` | New subscription purchase is completed |
| 2 | `invoice.payment_succeeded` | Auto-renewal payment is successful |
| 3 | `invoice.payment_failed` | Auto-renewal payment fails |
| 4 | `charge.refunded` | A refund is processed |
| 5 | `customer.subscription.updated` | Subscription is cancelled, paused, or updated |
| 6 | `customer.subscription.deleted` | Subscription is permanently deleted |

---

## Step 4 — Set the Webhook Secret

After creating the endpoint, Stripe will provide a **Signing Secret**.  
Add it to your `.env` file:

```env
STRIPE_SUBSCRIPTION_WEBHOOK_SECRET=whsec_xxxxxxxxxxxxxxxxxxxxxx
```

> ⚠️ Without this secret, webhook signature verification will fail and all requests will be ignored.

---

## Step 5 — Verify the Setup

Use the **"Send test webhook"** button in the Stripe Dashboard to test.  
If the server responds with `{"status": "success"}`, the setup is correct.

---

## Summary — Select Only These 6 Events

```
☑ checkout.session.completed
☑ invoice.payment_succeeded
☑ invoice.payment_failed
☑ charge.refunded
☑ customer.subscription.updated
☑ customer.subscription.deleted
```
