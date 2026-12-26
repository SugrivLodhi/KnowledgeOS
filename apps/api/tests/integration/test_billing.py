"""Billing with the simulated Razorpay gateway: checkout, signatures, webhooks, renewals, entitlements."""

from __future__ import annotations

import json
import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from app.core.db import system_session, utcnow
from app.core.errors import QuotaExceededError
from app.core.jobs import drain_inline_jobs
from app.modules.auth.models import User
from app.modules.billing import service as billing
from app.modules.billing.gateway import get_gateway
from app.modules.billing.models import BillingOrder, Subscription
from app.modules.observability.models import UsageRecord
from app.modules.observability.service import check_quota
from tests.conftest import add_member, register
from tests.helpers import create_assistant, pay_for_plan


async def _sub(acc: Any) -> dict[str, Any]:
    r = await acc.get("/api/v1/billing/subscription")
    assert r.status_code == 200, r.text
    return dict(r.json())


async def _db_sub(org_id: uuid.UUID) -> Subscription:
    async with system_session() as s:
        sub = await s.get(Subscription, org_id)
        assert sub is not None
        s.expunge(sub)
        return sub


async def _to_free(acc: Any) -> None:
    """End the trial the way the hourly job does."""
    sub = await _db_sub(acc.org_id)
    assert sub.trial_ends_at is not None
    assert await billing.process_org_renewal(acc.org_id, sub.trial_ends_at + timedelta(seconds=1)) == "trial_ended"


async def test_new_org_starts_on_business_trial(account):
    sub = await _sub(account)
    assert sub["status"] == "trialing"
    assert sub["plan"]["code"] == "business"
    assert sub["trial_days_left"] == 14
    assert sub["gateway_mode"] == "mock"
    assert sub["features"] == {"agents": True, "integrations": True, "evaluations": True}
    assert sub["seats"] == {"used": 1, "limit": 50}
    plans = (await account.client.get("/api/v1/billing/plans")).json()
    assert [p["code"] for p in plans] == ["free", "starter", "business", "enterprise"]


async def test_checkout_pay_verify_activates_plan_and_issues_gst_invoice(account):
    order = (await account.post("/api/v1/billing/checkout", json={"plan_code": "starter"})).json()
    assert order["kind"] == "new"
    assert order["gateway_order_id"].startswith("order_")
    assert order["breakdown"] == {
        "subtotal_paise": 299_900,
        "credit_paise": 0,
        "tax_paise": 53_982,  # 18% GST
        "total_paise": 353_882,
        "gst_percent": 18,
    }
    paid = await account.post(
        "/api/v1/billing/mock-razorpay/pay",
        json={"razorpay_order_id": order["gateway_order_id"], "method": "upi", "outcome": "success"},
    )
    body = paid.json()
    assert set(body) == {"razorpay_payment_id", "razorpay_order_id", "razorpay_signature"}
    r = await account.post("/api/v1/billing/checkout/verify", json=body)
    assert r.status_code == 200, r.text
    sub = r.json()
    assert sub["status"] == "active" and sub["plan"]["code"] == "starter"
    assert sub["payment_method_label"].startswith("UPI")
    assert sub["features"]["integrations"] is False

    # The gateway's webhook for the same payment arrives too: idempotent, nothing doubles.
    await drain_inline_jobs()
    invoices = (await account.get("/api/v1/billing/invoices")).json()["items"]
    assert len(invoices) == 1
    inv = invoices[0]
    assert inv["status"] == "paid" and inv["total_paise"] == 353_882
    assert inv["number"].startswith(f"KOS-{utcnow().year}-")
    detail = (await account.get(f"/api/v1/billing/invoices/{inv['id']}")).json()
    assert detail["billed_to"]["email"] == account.email
    assert detail["line_items"][0]["amount_paise"] == 299_900
    # Verifying again is harmless.
    again = await account.post("/api/v1/billing/checkout/verify", json=body)
    assert again.status_code == 200
    assert len((await account.get("/api/v1/billing/invoices")).json()["items"]) == 1


async def test_forged_signature_is_rejected(account):
    order = (await account.post("/api/v1/billing/checkout", json={"plan_code": "starter"})).json()
    r = await account.post(
        "/api/v1/billing/checkout/verify",
        json={
            "razorpay_order_id": order["gateway_order_id"],
            "razorpay_payment_id": "pay_forged000000000",
            "razorpay_signature": "0" * 64,
        },
    )
    assert r.status_code == 422
    assert r.json()["code"] == "payment_signature_invalid"
    assert (await _sub(account))["status"] == "trialing"


async def test_webhook_signature_and_idempotency(account, client):
    order = (await account.post("/api/v1/billing/checkout", json={"plan_code": "business"})).json()
    gw = get_gateway()
    hook = gw.webhook(
        "payment.captured",
        order_id=order["gateway_order_id"],
        payment_id="pay_webhookOnly0001",
        amount=order["amount"],
        currency="INR",
        method="card",
    )
    bad = await client.post(
        "/api/v1/billing/webhooks/razorpay",
        content=hook.body,
        headers={"X-Razorpay-Signature": "f" * 64, "X-Razorpay-Event-Id": hook.event_id},
    )
    assert bad.status_code == 401
    headers = {"X-Razorpay-Signature": hook.signature, "X-Razorpay-Event-Id": hook.event_id}
    r = await client.post("/api/v1/billing/webhooks/razorpay", content=hook.body, headers=headers)
    assert r.json() == {"status": "ok", "outcome": "fulfilled"}
    r = await client.post("/api/v1/billing/webhooks/razorpay", content=hook.body, headers=headers)
    assert r.json()["outcome"] == "duplicate"
    assert (await _sub(account))["status"] == "active"

    # A tampered amount (re-signed with the secret) is refused, never fulfilled.
    order2 = await account.post("/api/v1/billing/checkout", json={"plan_code": "business", "billing_cycle": "yearly"})
    o2 = order2.json()
    evil = gw.webhook(
        "payment.captured", order_id=o2["gateway_order_id"], payment_id="pay_x", amount=1, currency="INR", method="card"
    )
    r = await client.post(
        "/api/v1/billing/webhooks/razorpay",
        content=evil.body,
        headers={"X-Razorpay-Signature": evil.signature, "X-Razorpay-Event-Id": evil.event_id},
    )
    assert r.json()["outcome"] == "amount_mismatch"
    assert (await _sub(account))["billing_cycle"] == "monthly"


async def test_failed_payment_leaves_plan_unchanged(account):
    order = (await account.post("/api/v1/billing/checkout", json={"plan_code": "starter"})).json()
    r = await account.post(
        "/api/v1/billing/mock-razorpay/pay",
        json={"razorpay_order_id": order["gateway_order_id"], "method": "card", "outcome": "failure"},
    )
    assert r.status_code == 200
    assert r.json()["error"]["reason"] == "payment_failed"
    await drain_inline_jobs()  # the payment.failed webhook
    async with system_session() as s:
        o = (await s.execute(select(BillingOrder).where(BillingOrder.org_id == account.org_id))).scalar_one()
        assert o.status == "attempted" and o.attempts == 1
    sub = await _sub(account)
    assert sub["status"] == "trialing"
    assert (await account.get("/api/v1/billing/invoices")).json()["items"] == []
    # The customer can retry the same order and succeed.
    ok = await account.post(
        "/api/v1/billing/mock-razorpay/pay",
        json={"razorpay_order_id": order["gateway_order_id"], "method": "netbanking", "outcome": "success"},
    )
    assert (await account.post("/api/v1/billing/checkout/verify", json=ok.json())).status_code == 200
    assert (await _sub(account))["plan"]["code"] == "starter"


async def test_upgrade_is_prorated_and_downgrade_is_scheduled(account):
    await pay_for_plan(account, "starter")
    up = (await account.post("/api/v1/billing/checkout", json={"plan_code": "business"})).json()
    assert up["kind"] == "upgrade"
    assert 0 < up["breakdown"]["credit_paise"] <= 299_900
    net = 999_900 - up["breakdown"]["credit_paise"]
    assert up["breakdown"]["tax_paise"] == (net * 18 + 50) // 100

    down = await account.post("/api/v1/billing/checkout", json={"plan_code": "free"})
    assert down.status_code == 422  # free is not bought
    await pay_for_plan(account, "business")
    r = await account.post("/api/v1/billing/checkout", json={"plan_code": "starter"})
    assert r.status_code == 409 and r.json()["code"] == "downgrade_is_scheduled"
    r = await account.post("/api/v1/billing/subscription/change", json={"plan_code": "starter"})
    assert r.status_code == 200
    assert r.json()["pending_plan"]["code"] == "starter"
    assert r.json()["plan"]["code"] == "business"  # still business until period end

    sub = await _db_sub(account.org_id)
    assert sub.current_period_end is not None
    outcome = await billing.process_org_renewal(account.org_id, sub.current_period_end + timedelta(minutes=1))
    assert outcome == "renewed"
    after = await _sub(account)
    assert after["plan"]["code"] == "starter" and after["pending_plan"] is None
    renewal = (await account.get("/api/v1/billing/invoices")).json()["items"][0]
    assert renewal["reason"] == "renewal" and renewal["subtotal_paise"] == 299_900
    # periods are contiguous
    assert after["current_period_start"].startswith(sub.current_period_end.isoformat()[:19])


async def test_renewal_failure_grace_and_recovery(account):
    await pay_for_plan(account, "starter")
    async with system_session() as s:
        await s.execute(
            update(Subscription).where(Subscription.org_id == account.org_id).values(mock_fail_next_charge=True)
        )
    end = (await _db_sub(account.org_id)).current_period_end
    assert end is not None
    assert await billing.process_org_renewal(account.org_id, end + timedelta(minutes=1)) == "payment_failed"
    sub = await _sub(account)
    assert sub["status"] == "past_due"
    assert sub["effective_plan"]["code"] == "starter"  # keeps working during grace
    assert sub["grace_ends_at"] is not None
    failed = (await account.get("/api/v1/billing/invoices")).json()["items"][0]
    assert failed["status"] == "failed"
    # No retry within 24h; the next day the retry succeeds (the test flag is one-shot).
    assert await billing.process_org_renewal(account.org_id, end + timedelta(hours=2)) == "noop"
    assert await billing.process_org_renewal(account.org_id, end + timedelta(hours=25)) == "renewed"
    assert (await _sub(account))["status"] == "active"


async def test_grace_expiry_downgrades_to_free(account):
    await pay_for_plan(account, "starter")
    async with system_session() as s:
        await s.execute(
            update(Subscription).where(Subscription.org_id == account.org_id).values(payment_method_token=None)
        )
    end = (await _db_sub(account.org_id)).current_period_end
    assert end is not None
    assert await billing.process_org_renewal(account.org_id, end + timedelta(minutes=1)) == "payment_failed"
    assert await billing.process_org_renewal(account.org_id, end + timedelta(days=8)) == "expired"
    sub = await _sub(account)
    assert sub["status"] == "free" and sub["plan"]["code"] == "free"


async def test_cancel_at_period_end_and_resume(account):
    await pay_for_plan(account, "starter")
    r = (await account.post("/api/v1/billing/subscription/cancel")).json()
    assert r["cancel_at_period_end"] is True and r["status"] == "active"
    r = (await account.post("/api/v1/billing/subscription/resume")).json()
    assert r["cancel_at_period_end"] is False
    await account.post("/api/v1/billing/subscription/cancel")
    end = (await _db_sub(account.org_id)).current_period_end
    assert end is not None
    assert await billing.process_org_renewal(account.org_id, end + timedelta(minutes=1)) == "cancelled"
    assert (await _sub(account))["plan"]["code"] == "free"
    # The hourly job processes due subscriptions across orgs.
    counts = await billing.process_renewals((end + timedelta(days=40)).isoformat())
    assert counts.get("free_period_reset", 0) >= 1


async def test_free_plan_entitlements_return_402(account, client):
    await _to_free(account)
    r = await account.post(f"/api/v1/workspaces/{account.workspace_id}/assistants", json={"name": "A", "mode": "agent"})
    assert r.status_code == 402
    body = r.json()
    assert body["code"] == "plan_upgrade_required"
    assert body["required_plan"] == "starter" and body["feature"] == "agents"
    assert (await account.post("/api/v1/workspaces", json={"name": "Second"})).status_code == 402
    r = await account.post("/api/v1/mcp-servers", json={"name": "M", "url": "http://127.0.0.1:9/mcp"})
    assert r.status_code == 402 and r.json()["required_plan"] == "business"
    # Seats: Free has 3; the owner plus two pending invitations fill them.
    for i in range(2):
        r = await account.post(
            "/api/v1/orgs/current/invitations", json={"email": f"p{i}@example.com", "role": "member"}
        )
        assert r.status_code == 201
    r = await account.post("/api/v1/orgs/current/invitations", json={"email": "p9@example.com", "role": "member"})
    assert r.status_code == 402
    # Chat-mode assistants stay available on Free.
    assert (await create_assistant(account, name="Chat only"))["mode"] == "chat"


async def test_plan_token_cap_blocks_model_calls(account):
    await _to_free(account)  # Free: 200k tokens per period
    async with system_session() as s:
        s.add(
            UsageRecord(
                org_id=account.org_id,
                operation="chat",
                provider="fake",
                model="m",
                input_tokens=150_000,
                output_tokens=60_000,
            )
        )
    with pytest.raises(QuotaExceededError) as e:
        await check_quota(account.org_id)
    assert e.value.code == "plan_token_limit"
    meter = (await _sub(account))["tokens"]
    assert meter["used"] == 210_000 and meter["limit"] == 200_000


async def test_only_owner_manages_billing(account, client, app):
    from httpx import ASGITransport, AsyncClient

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c2:
        admin = await register(c2, org="Other")
        await add_member(account, admin, role="admin")
        admin.org_id = account.org_id
        assert (await admin.get("/api/v1/billing/subscription")).status_code == 200
        assert (await admin.post("/api/v1/billing/checkout", json={"plan_code": "starter"})).status_code == 403
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c3:
        member = await register(c3, org="Third")
        await add_member(account, member, role="member")
        member.org_id = account.org_id
        assert (await member.get("/api/v1/billing/subscription")).status_code == 403


async def test_platform_console_is_hidden_and_works_for_platform_admin(account, other_account):
    assert (await account.get("/api/v1/billing/platform/overview")).status_code == 404
    await pay_for_plan(other_account, "business", "yearly")
    async with system_session() as s:
        await s.execute(update(User).where(User.id == account.user_id).values(is_platform_admin=True))
    me = (await account.get("/api/v1/auth/me")).json()
    assert me["user"]["is_platform_admin"] is True
    ov = (await account.get("/api/v1/billing/platform/overview")).json()
    assert ov["organizations"] == 2
    assert ov["mrr_paise"] == 9_999_000 // 12
    assert ov["revenue_30d_paise"] == 9_999_000
    orgs = (await account.get("/api/v1/billing/platform/orgs")).json()
    assert {o["plan_code"] for o in orgs} == {"business"}

    # Simulate a declined renewal for the paying customer, then end its grace period.
    r = await account.post(f"/api/v1/billing/platform/orgs/{other_account.org_id}/simulate", json={"action": "fail"})
    assert r.json() == {"outcome": "payment_failed"}
    r = await account.post(
        f"/api/v1/billing/platform/orgs/{other_account.org_id}/simulate", json={"action": "end_grace"}
    )
    assert r.json() == {"outcome": "expired"}
    # Assign Enterprise (sales-assisted) to it, extend our own trial.
    r = await account.post(
        f"/api/v1/billing/platform/orgs/{other_account.org_id}/assign-plan",
        json={"plan_code": "enterprise", "months": 12},
    )
    assert r.status_code == 204
    assert (await _sub(other_account))["plan"]["code"] == "enterprise"
    before = (await _db_sub(account.org_id)).trial_ends_at
    r = await account.post(f"/api/v1/billing/platform/orgs/{account.org_id}/extend-trial", json={"days": 7})
    assert r.status_code == 204
    after = (await _db_sub(account.org_id)).trial_ends_at
    assert before and after and after - before == timedelta(days=7)
    audit = (await other_account.get("/api/v1/audit-logs")).json()["items"]
    assert "billing.plan_assign" in {a["action"] for a in audit}


async def test_webhook_payload_is_razorpay_shaped(account):
    order = (await account.post("/api/v1/billing/checkout", json={"plan_code": "starter"})).json()
    hook = get_gateway().webhook(
        "payment.failed",
        order_id=order["gateway_order_id"],
        payment_id="pay_1",
        amount=1,
        currency="INR",
        method="card",
        error="declined",
    )
    event = json.loads(hook.body)
    assert event["event"] == "payment.failed"
    assert event["payload"]["payment"]["entity"]["error_description"] == "declined"
    assert hook.event_id.startswith("evt_")
