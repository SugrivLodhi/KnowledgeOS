"""Payment gateway: Razorpay's flow, simulated.

Real Razorpay (what a production adapter would call):
1. Server creates an *order* (``POST /v1/orders``: amount in paise, currency, receipt).
2. The browser opens Razorpay Checkout with ``key_id`` + ``order_id``; the customer pays.
3. Checkout returns ``razorpay_payment_id``, ``razorpay_order_id`` and ``razorpay_signature`` =
   HMAC-SHA256(``order_id|payment_id``, key_secret); the server verifies it before fulfilling.
4. Razorpay also POSTs webhooks (``payment.captured``, ``payment.failed``) signed with
   HMAC-SHA256(raw body, webhook_secret) in ``X-Razorpay-Signature``, with ``X-Razorpay-Event-Id``.
5. Renewals charge a saved payment method (a token from a previous payment).

``MockRazorpayGateway`` implements the server side of 1, 3 and 5 locally and *produces* the
signatures and webhooks Razorpay would send, so the verification and fulfilment code paths are the
real ones. No network calls, no real money. The signature helpers are the production algorithms.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import string
import time
from dataclasses import dataclass
from typing import Any, Protocol

from app.core.config import get_settings

_ALPHABET = string.ascii_letters + string.digits


def _rid(prefix: str) -> str:
    """Razorpay-style id: prefix + 14 alphanumerics (e.g. order_NmbG2F4qZp1XyA)."""
    return prefix + "".join(secrets.choice(_ALPHABET) for _ in range(14))


def payment_signature(order_id: str, payment_id: str, key_secret: str) -> str:
    return hmac.new(key_secret.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


def verify_payment_signature(order_id: str, payment_id: str, signature: str, key_secret: str) -> bool:
    return hmac.compare_digest(payment_signature(order_id, payment_id, key_secret), signature)


def webhook_signature(body: bytes, webhook_secret: str) -> str:
    return hmac.new(webhook_secret.encode(), body, hashlib.sha256).hexdigest()


def verify_webhook_signature(body: bytes, signature: str, webhook_secret: str) -> bool:
    return hmac.compare_digest(webhook_signature(body, webhook_secret), signature)


@dataclass(frozen=True)
class GatewayOrder:
    id: str
    amount: int
    currency: str
    receipt: str


@dataclass(frozen=True)
class ChargeResult:
    success: bool
    payment_id: str
    error: str | None = None


@dataclass(frozen=True)
class SignedWebhook:
    event_id: str
    body: bytes
    signature: str


class PaymentGateway(Protocol):
    name: str

    async def create_order(
        self, *, amount: int, currency: str, receipt: str, notes: dict[str, str]
    ) -> GatewayOrder: ...

    async def charge_saved_method(
        self, *, token: str | None, amount: int, currency: str, receipt: str, force_fail: bool = False
    ) -> ChargeResult: ...


class MockRazorpayGateway:
    name = "mock"

    async def create_order(self, *, amount: int, currency: str, receipt: str, notes: dict[str, str]) -> GatewayOrder:
        return GatewayOrder(id=_rid("order_"), amount=amount, currency=currency, receipt=receipt)

    async def charge_saved_method(
        self, *, token: str | None, amount: int, currency: str, receipt: str, force_fail: bool = False
    ) -> ChargeResult:
        payment_id = _rid("pay_")
        if not token:
            return ChargeResult(False, payment_id, "No saved payment method")
        if force_fail:
            return ChargeResult(False, payment_id, "Card declined by issuer (simulated)")
        return ChargeResult(True, payment_id)

    # --- what Razorpay itself would do (checkout popup + webhooks) ----------------------------

    def complete_checkout(self, order_id: str) -> tuple[str, str]:
        """Customer paid in Checkout: returns (payment_id, signature) as Checkout's handler gets them."""
        payment_id = _rid("pay_")
        return payment_id, payment_signature(order_id, payment_id, get_settings().razorpay_key_secret)

    def webhook(
        self,
        event: str,
        *,
        order_id: str,
        payment_id: str,
        amount: int,
        currency: str,
        method: str,
        error: str | None = None,
    ) -> SignedWebhook:
        entity: dict[str, Any] = {
            "id": payment_id,
            "entity": "payment",
            "amount": amount,
            "currency": currency,
            "status": "captured" if event == "payment.captured" else "failed",
            "order_id": order_id,
            "method": method,
        }
        if error:
            entity["error_code"] = "BAD_REQUEST_ERROR"
            entity["error_description"] = error
        payload = {
            "entity": "event",
            "event": event,
            "contains": ["payment"],
            "payload": {"payment": {"entity": entity}},
            "created_at": int(time.time()),
        }
        body = json.dumps(payload, separators=(",", ":")).encode()
        return SignedWebhook(_rid("evt_"), body, webhook_signature(body, get_settings().razorpay_webhook_secret))


def get_gateway() -> MockRazorpayGateway:
    """The only implementation today. A real adapter would make the same calls over Razorpay's API."""
    return MockRazorpayGateway()


def payment_method_label(method: str) -> str:
    return {
        "card": "Visa •••• 1111 (test)",
        "upi": "UPI success@razorpay (test)",
        "netbanking": "Netbanking (test)",
    }.get(method, method)
