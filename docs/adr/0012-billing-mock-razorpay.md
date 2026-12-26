# ADR-0012: Subscription billing with a simulated Razorpay gateway

* Status: Accepted
* Date: 2026-12-26

## Context

The requirements put billing out of scope for v1. The owner then asked for a revenue model that
works end to end, built "with Razorpay but no real API, only mock data". So the flow must be
testable locally with no Razorpay account, no network calls and no money, and it must not be
mistaken for a working payment integration.

## Decision

1. **Subscriptions per organization.**
   * Plans are defined in code (`app/modules/billing/plans.py`): Free, Starter (₹2,999/month),
     Business (₹9,999/month) and Enterprise (assigned by the platform owner).
   * Yearly billing costs 10× the monthly price.
   * New organizations get a 14-day Business trial.
   * Money is stored as integer paise. GST is 18% (configurable), added on top and rounded half up.
2. **Razorpay's flow, simulated at the gateway boundary.**
   * `MockRazorpayGateway` creates orders with Razorpay-style ids.
   * It returns what Checkout would hand the browser (`razorpay_payment_id`, `razorpay_order_id`,
     `razorpay_signature`).
   * It produces signed `payment.captured` / `payment.failed` webhooks.
   * Signatures use Razorpay's documented algorithms: HMAC-SHA256 of `order_id|payment_id` with
     the key secret, and of the raw webhook body with the webhook secret. The verification and
     fulfilment code is therefore the code a real integration would run.
   * A test-mode dialog in the web app stands in for the Checkout popup and is labelled
     "TEST MODE (simulated)".
3. **Idempotent fulfilment.**
   * The browser's signature verification and the gateway's webhook may both deliver the same
     payment, in either order.
   * Fulfilment locks the order row and does nothing if the order is already paid.
   * Webhook events are recorded in `billing_events` (unique gateway event id).
   * A webhook whose amount differs from the order is refused.
4. **Renewals run as an hourly Celery beat job** (`billing.process_renewals`). It handles:
   * trial expiry;
   * charges to the saved payment token, plus token overage on Business;
   * scheduled downgrades and cancellations;
   * failed charges, which move the subscription to `past_due`, retry daily and fall to Free after
     a 7-day grace period;
   * the monthly allowance reset on Free.
5. **Entitlements are enforced in the services, not the UI.** Seats, workspaces, feature flags
   (agents, integrations, evaluations), a per-period token hard cap and the plan's request rate
   are all checked server-side. A missing feature or capacity returns HTTP 402
   `plan_upgrade_required` with the required plan. The token cap returns 429 `plan_token_limit`.
6. **Billing permissions.** Only org owners manage billing (`billing:manage`). Admins can view it.
7. **Platform-owner console.**
   * It shows MRR/ARR, revenue and failed payments across tenants, and supports assigning plans,
     extending trials and simulating renewals.
   * It is restricted to `users.is_platform_admin`, which is set only from the CLI
     (`python -m app.cli grant-platform-admin`).
   * Other users get 404.
8. **Production guard.** Settings refuse `ENVIRONMENT=production` with billing enabled, because the
   only gateway is the mock. The production compose file sets `BILLING_ENABLED=false`.

## Consequences

* The whole revenue loop (trial → checkout → invoice → renewal → failure → grace → downgrade) can
  be exercised locally and in tests without any external account.
* Going live needs a real adapter implementing the same `PaymentGateway` protocol:
  * Orders API, Checkout.js, saved-card or recurring tokens (Razorpay Subscriptions or tokenised
    payments) and the webhook endpoint registration.
  * Real GST registration and invoice-numbering rules.
  * A review of refunds and disputes, which are **not built**.
* Plans live in code, so price changes need a deploy. That is acceptable for this stage, and a
  table is the upgrade path.

## References

* Razorpay payment signature verification: https://razorpay.com/docs/payments/server-integration/python/integration-steps/#verify-payment-signature
* Razorpay webhook validation: https://razorpay.com/docs/webhooks/validate-test/
* Razorpay Orders API: https://razorpay.com/docs/api/orders/
