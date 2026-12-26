"""Subscriptions, entitlements, checkout, webhooks and renewals.

Lifecycle of an organization's subscription::

    register ──▶ trialing (Business, BILLING_TRIAL_DAYS) ──trial ends──▶ free
    free/trialing ──checkout paid──▶ active ──period ends──▶ renewal charge
        success ─▶ active (next period)       failure ─▶ past_due ─(retry daily)─▶ active
                                                        └─(grace over)─▶ free
    active ──cancel──▶ active, cancel_at_period_end ──period ends──▶ free
    active ──downgrade──▶ pending plan applied (and charged) at period end
    active ──upgrade──▶ checkout now, unused time of the current period credited

Fulfilment is idempotent (row lock on the order) because both the browser's signature verification
and the gateway's ``payment.captured`` webhook may deliver the same payment, in either order.
Entitlement checks are no-ops when ``BILLING_ENABLED`` is false.
"""

from __future__ import annotations

import calendar
import json
import math
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.context import TenantCtx
from app.core.db import system_session, utcnow
from app.core.errors import (
    AuthenticationError,
    ConflictError,
    NotFoundError,
    PaymentRequiredError,
    ValidationFailedError,
)
from app.core.jobs import enqueue, job
from app.core.pagination import build_page, paginate_query
from app.core.types import OrgRole
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.billing.gateway import (
    get_gateway,
    payment_method_label,
    verify_payment_signature,
    verify_webhook_signature,
)
from app.modules.billing.models import (
    ACTIVE,
    FREE,
    ORDER_ATTEMPTED,
    ORDER_PAID,
    PAST_DUE,
    TRIALING,
    BillingEvent,
    BillingOrder,
    Invoice,
    Subscription,
)
from app.modules.billing.plans import (
    FREE_PLAN,
    PLANS,
    TRIAL_PLAN,
    Cycle,
    Feature,
    Plan,
    cheapest_plan_with,
    get_plan,
)
from app.modules.billing.schemas import (
    Breakdown,
    CheckoutOut,
    InvoiceDetail,
    InvoiceOut,
    Meter,
    PlanOut,
    SubscriptionOut,
    TokenMeter,
)
from app.modules.observability.models import UsageRecord
from app.modules.orgs.models import Invitation, Organization, OrganizationMembership, OrgQuota
from app.modules.workspaces.models import Workspace

log = structlog.get_logger(__name__)

SELLER = {
    "name": "KnowledgeOS (demo seller)",
    "address": "Test mode: no real company or tax registration",
    "gstin": "TEST-GSTIN-0000",
}
RETRY_INTERVAL = timedelta(hours=24)

# --------------------------------------------------------------------------- helpers


def add_months(dt: datetime, months: int) -> datetime:
    month = dt.month - 1 + months
    year = dt.year + month // 12
    month = month % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def period_end(start: datetime, cycle: str) -> datetime:
    return add_months(start, 12 if cycle == "yearly" else 1)


def gst(net_paise: int) -> int:
    return (net_paise * get_settings().billing_gst_percent + 50) // 100  # round half up


def monthly_equivalent(plan: Plan, cycle: str) -> int:
    return plan.price("yearly") // 12 if cycle == "yearly" else plan.price("monthly")


def plan_out(p: Plan) -> PlanOut:
    return PlanOut(
        code=p.code,
        name=p.name,
        description=p.description,
        rank=p.rank,
        monthly_paise=p.price("monthly"),
        yearly_paise=p.price("yearly"),
        seats=p.seats,
        workspaces=p.workspaces,
        included_tokens=p.included_tokens,
        token_hard_cap=p.token_hard_cap,
        overage_paise_per_1k_tokens=p.overage_paise_per_1k_tokens,
        requests_per_minute=p.requests_per_minute,
        features=sorted(p.features),
        self_serve=p.self_serve,
    )


def list_plans() -> list[PlanOut]:
    return [plan_out(p) for p in sorted(PLANS.values(), key=lambda p: p.rank)]


def effective_plan(sub: Subscription) -> Plan:
    """The plan whose limits apply right now (past_due keeps its plan during the grace period)."""
    if sub.status in (TRIALING, ACTIVE, PAST_DUE):
        return get_plan(sub.plan_code)
    return get_plan(FREE_PLAN)


async def _invoice_number(session: AsyncSession) -> str:
    n = await session.scalar(text("SELECT nextval('invoice_number_seq')"))
    return f"KOS-{utcnow().year}-{int(n or 0):06d}"


async def apply_plan_limits(session: AsyncSession, org_id: uuid.UUID, plan: Plan, period_start: datetime) -> None:
    quota = await session.get(OrgQuota, org_id)
    if quota is None:
        s = get_settings()
        quota = OrgQuota(
            org_id=org_id,
            monthly_token_limit=s.default_monthly_token_quota,
            requests_per_minute=s.default_requests_per_minute,
        )
        session.add(quota)
    quota.plan_token_cap = plan.token_hard_cap
    quota.plan_requests_per_minute = plan.requests_per_minute
    quota.plan_period_start = period_start


async def start_trial(session: AsyncSession, org_id: uuid.UUID) -> Subscription:
    """New organizations start on a Business trial (called inside org creation)."""
    now = utcnow()
    days = get_settings().billing_trial_days
    plan_code, status = (TRIAL_PLAN, TRIALING) if days > 0 else (FREE_PLAN, FREE)
    end = now + timedelta(days=days) if days > 0 else period_end(now, "monthly")
    sub = Subscription(
        org_id=org_id,
        plan_code=plan_code,
        status=status,
        billing_cycle="monthly",
        current_period_start=now,
        current_period_end=end,
        trial_ends_at=end if status == TRIALING else None,
    )
    session.add(sub)
    await session.flush()
    await apply_plan_limits(session, org_id, get_plan(plan_code), now)
    return sub


async def get_subscription(session: AsyncSession, org_id: uuid.UUID, *, lock: bool = False) -> Subscription:
    stmt = select(Subscription).where(Subscription.org_id == org_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    sub = (await session.execute(stmt)).scalar_one_or_none()
    if sub is None:  # organizations created before billing existed and not backfilled
        log.warning("subscription_missing_created_free", org_id=str(org_id))
        now = utcnow()
        sub = Subscription(
            org_id=org_id,
            plan_code=FREE_PLAN,
            status=FREE,
            billing_cycle="monthly",
            current_period_start=now,
            current_period_end=period_end(now, "monthly"),
        )
        session.add(sub)
        await session.flush()
        await apply_plan_limits(session, org_id, get_plan(FREE_PLAN), now)
    return sub


# --------------------------------------------------------------------------- entitlements


def _upgrade_error(detail: str, *, plan: Plan, feature: str | None = None, required: Plan | None = None) -> Exception:
    extra: dict[str, Any] = {"plan": plan.code}
    if feature:
        extra["feature"] = feature
    if required:
        extra["required_plan"] = required.code
    return PaymentRequiredError(detail, extra=extra)


async def require_feature(session: AsyncSession, org_id: uuid.UUID, feature: Feature) -> None:
    if not get_settings().billing_enabled:
        return
    plan = effective_plan(await get_subscription(session, org_id))
    if not plan.has(feature):
        required = cheapest_plan_with(feature)
        label = {"agents": "Agents", "integrations": "MCP and HTTP integrations", "evaluations": "Evaluations"}[feature]
        raise _upgrade_error(
            f"{label} are not included in the {plan.name} plan. Upgrade to {required.name} or higher.",
            plan=plan,
            feature=feature,
            required=required,
        )


async def seats_used(session: AsyncSession, org_id: uuid.UUID, *, include_pending: bool = True) -> int:
    members = int(
        await session.scalar(
            select(func.count()).select_from(OrganizationMembership).where(OrganizationMembership.org_id == org_id)
        )
        or 0
    )
    if not include_pending:
        return members
    pending = int(
        await session.scalar(
            select(func.count())
            .select_from(Invitation)
            .where(Invitation.org_id == org_id, Invitation.accepted_at.is_(None), Invitation.expires_at > utcnow())
        )
        or 0
    )
    return members + pending


async def require_seat(session: AsyncSession, org_id: uuid.UUID, *, include_pending: bool = True) -> None:
    """Before inviting (members + pending invitations) or accepting (members only)."""
    if not get_settings().billing_enabled:
        return
    plan = effective_plan(await get_subscription(session, org_id))
    if plan.seats is None:
        return
    used = await seats_used(session, org_id, include_pending=include_pending)
    if used >= plan.seats:
        raise _upgrade_error(
            f"The {plan.name} plan includes {plan.seats} seats and all are in use (members and pending "
            "invitations). Upgrade or remove a member.",
            plan=plan,
        )


async def require_workspace_slot(session: AsyncSession, org_id: uuid.UUID) -> None:
    if not get_settings().billing_enabled:
        return
    plan = effective_plan(await get_subscription(session, org_id))
    if plan.workspaces is None:
        return
    used = int(await session.scalar(select(func.count()).select_from(Workspace).where(Workspace.org_id == org_id)) or 0)
    if used >= plan.workspaces:
        raise _upgrade_error(
            f"The {plan.name} plan includes {plan.workspaces} workspace(s). Upgrade to add more.", plan=plan
        )


async def tokens_used_since(
    session: AsyncSession, org_id: uuid.UUID, start: datetime, end: datetime | None = None
) -> int:
    stmt = select(func.coalesce(func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens), 0)).where(
        UsageRecord.org_id == org_id, UsageRecord.created_at >= start
    )
    if end is not None:
        stmt = stmt.where(UsageRecord.created_at < end)
    return int(await session.scalar(stmt) or 0)


def overage_paise(plan: Plan, tokens: int) -> int:
    if plan.overage_paise_per_1k_tokens is None or plan.included_tokens is None or tokens <= plan.included_tokens:
        return 0
    return math.ceil((tokens - plan.included_tokens) / 1000) * plan.overage_paise_per_1k_tokens


# --------------------------------------------------------------------------- views


async def subscription_view(session: AsyncSession, ctx: TenantCtx) -> SubscriptionOut:
    s = get_settings()
    sub = await get_subscription(session, ctx.org_id)
    plan, eff = get_plan(sub.plan_code), effective_plan(sub)
    now = utcnow()
    quota = await session.get(OrgQuota, ctx.org_id)
    since = (quota.plan_period_start if quota and quota.plan_period_start else None) or sub.current_period_start
    tokens = await tokens_used_since(session, ctx.org_id, since)
    workspaces = int(
        await session.scalar(select(func.count()).select_from(Workspace).where(Workspace.org_id == ctx.org_id)) or 0
    )
    trial_left = None
    if sub.status == TRIALING and sub.trial_ends_at:
        trial_left = max(0, math.ceil((sub.trial_ends_at - now).total_seconds() / 86400))
    grace_end = sub.past_due_since + timedelta(days=s.billing_grace_days) if sub.past_due_since else None
    return SubscriptionOut(
        billing_enabled=s.billing_enabled,
        gateway_mode=get_gateway().name,
        plan=plan_out(plan),
        effective_plan=plan_out(eff),
        status=sub.status,
        billing_cycle=sub.billing_cycle,
        current_period_start=sub.current_period_start,
        current_period_end=sub.current_period_end,
        trial_ends_at=sub.trial_ends_at,
        trial_days_left=trial_left,
        cancel_at_period_end=sub.cancel_at_period_end,
        pending_plan=plan_out(get_plan(sub.pending_plan_code)) if sub.pending_plan_code else None,
        pending_cycle=sub.pending_cycle,
        past_due_since=sub.past_due_since,
        grace_ends_at=grace_end,
        payment_method_label=sub.payment_method_label,
        tokens=TokenMeter(
            used=tokens,
            limit=eff.token_hard_cap,
            included=eff.included_tokens,
            estimated_overage_paise=overage_paise(eff, tokens) if sub.status == ACTIVE else 0,
        ),
        seats=Meter(used=await seats_used(session, ctx.org_id), limit=eff.seats),
        workspaces=Meter(used=workspaces, limit=eff.workspaces),
        features={f: eff.has(f) for f in ("agents", "integrations", "evaluations")},
        gst_percent=s.billing_gst_percent,
        currency=s.billing_currency,
    )


# --------------------------------------------------------------------------- checkout


def _classify(sub: Subscription, target: Plan, cycle: str) -> str:
    """new | upgrade | renewal, or raise for changes that must be scheduled instead."""
    current = get_plan(sub.plan_code)
    if sub.status in (TRIALING, FREE) or not current.is_paid:
        return "new"
    if sub.status == PAST_DUE:
        if target.code == current.code and cycle == sub.billing_cycle:
            return "renewal"
        return "new"
    # active paid subscription
    if target.code == current.code and cycle == sub.billing_cycle:
        raise ConflictError(f"You are already on {target.name} ({cycle})", code="already_on_plan")
    upgrade = target.rank > current.rank or (
        target.code == current.code and sub.billing_cycle == "monthly" and cycle == "yearly"
    )
    if not upgrade:
        raise ConflictError(
            "Downgrades take effect at the end of the current period. Use 'change plan' instead of checkout.",
            code="downgrade_is_scheduled",
        )
    return "upgrade"


def _credit(sub: Subscription, now: datetime) -> int:
    """Unused share of the current paid period (prorated by time)."""
    if sub.status != ACTIVE or sub.current_period_end is None:
        return 0
    total = (sub.current_period_end - sub.current_period_start).total_seconds()
    left = (sub.current_period_end - now).total_seconds()
    if total <= 0 or left <= 0:
        return 0
    return int(get_plan(sub.plan_code).price(sub.billing_cycle) * left / total)


async def create_checkout(session: AsyncSession, ctx: TenantCtx, plan_code: str, cycle: Cycle) -> CheckoutOut:
    s = get_settings()
    try:
        target = get_plan(plan_code)
    except KeyError as e:
        raise NotFoundError("Unknown plan") from e
    if not target.self_serve or not target.is_paid:
        raise ValidationFailedError(f"The {target.name} plan cannot be bought through checkout", code="not_purchasable")
    sub = await get_subscription(session, ctx.org_id, lock=True)
    kind = _classify(sub, target, cycle)
    now = utcnow()
    subtotal = target.price(cycle)
    credit = min(_credit(sub, now), subtotal) if kind == "upgrade" else 0
    tax = gst(subtotal - credit)
    total = subtotal - credit + tax
    order = BillingOrder(
        org_id=ctx.org_id,
        gateway_order_id=f"pending_{uuid.uuid4().hex}",
        plan_code=target.code,
        billing_cycle=cycle,
        kind=kind,
        subtotal_paise=subtotal,
        credit_paise=credit,
        tax_paise=tax,
        total_paise=total,
        currency=s.billing_currency,
        created_by=ctx.user_id,
    )
    session.add(order)
    await session.flush()
    fulfilled = False
    if total == 0:  # credit covered everything: nothing to charge
        order.gateway_order_id = f"credit_{order.id.hex[:20]}"
        await session.flush()
        await fulfil_order(session, order, payment_id=None, method="credit")
        fulfilled = True
    else:
        gw_order = await get_gateway().create_order(
            amount=total, currency=order.currency, receipt=str(order.id), notes={"org_id": str(ctx.org_id)}
        )
        order.gateway_order_id = gw_order.id
    await audit.record(
        session,
        ctx,
        "billing.checkout_create",
        "billing_order",
        order.id,
        {"plan": target.code, "cycle": cycle, "kind": kind, "total_paise": total},
    )
    org = await session.get(Organization, ctx.org_id)
    return CheckoutOut(
        order_id=order.id,
        gateway_order_id=None if fulfilled else order.gateway_order_id,
        key_id=s.razorpay_key_id,
        amount=total,
        currency=order.currency,
        kind=kind,
        plan=plan_out(target),
        billing_cycle=cycle,
        breakdown=Breakdown(
            subtotal_paise=subtotal,
            credit_paise=credit,
            tax_paise=tax,
            total_paise=total,
            gst_percent=s.billing_gst_percent,
        ),
        prefill={"name": org.name if org else "", "email": ctx.email},
        gateway_mode=get_gateway().name,
        fulfilled=fulfilled,
    )


async def _order_by_gateway_id(session: AsyncSession, gateway_order_id: str, *, lock: bool = False) -> BillingOrder:
    stmt = select(BillingOrder).where(BillingOrder.gateway_order_id == gateway_order_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    order = (await session.execute(stmt)).scalar_one_or_none()
    if order is None:
        raise NotFoundError("Order not found")
    return order


async def verify_checkout(
    session: AsyncSession, ctx: TenantCtx, gateway_order_id: str, payment_id: str, signature: str
) -> SubscriptionOut:
    """Checkout's success handler: verify Razorpay's signature, then fulfil (idempotent)."""
    order = await _order_by_gateway_id(session, gateway_order_id, lock=True)  # RLS: only this org's orders
    if not verify_payment_signature(gateway_order_id, payment_id, signature, get_settings().razorpay_key_secret):
        await audit.record(session, ctx, "billing.signature_invalid", "billing_order", order.id)
        raise ValidationFailedError("Payment signature verification failed", code="payment_signature_invalid")
    await fulfil_order(session, order, payment_id=payment_id, method=order.payment_method or "card")
    await session.flush()
    return await subscription_view(session, ctx)


async def fulfil_order(session: AsyncSession, order: BillingOrder, *, payment_id: str | None, method: str) -> bool:
    """Activate the paid plan and issue the invoice. Returns False if the order was already paid."""
    locked = (
        await session.execute(
            select(BillingOrder)
            .where(BillingOrder.id == order.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    if locked.status == ORDER_PAID:
        return False
    now = utcnow()
    locked.status, locked.gateway_payment_id, locked.paid_at = ORDER_PAID, payment_id, now
    plan = get_plan(locked.plan_code)
    sub = await get_subscription(session, locked.org_id, lock=True)
    previous = {"plan": sub.plan_code, "status": sub.status}
    end = period_end(now, locked.billing_cycle)
    sub.plan_code, sub.billing_cycle, sub.status = plan.code, locked.billing_cycle, ACTIVE
    sub.current_period_start, sub.current_period_end = now, end
    sub.trial_ends_at = None
    sub.cancel_at_period_end = False
    sub.pending_plan_code = sub.pending_cycle = None
    sub.past_due_since = sub.last_charge_attempt_at = None
    if method != "credit":
        sub.payment_method_token = "token_" + secrets.token_hex(7)
        sub.payment_method_label = payment_method_label(method)
    items: list[dict[str, Any]] = [
        {"description": f"{plan.name} plan, {locked.billing_cycle}", "amount_paise": locked.subtotal_paise}
    ]
    if locked.credit_paise:
        items.append({"description": "Credit for unused time on previous plan", "amount_paise": -locked.credit_paise})
    await _issue_invoice(
        session,
        org_id=locked.org_id,
        status="paid",
        reason=locked.kind,
        plan=plan,
        cycle=locked.billing_cycle,
        period=(now, end),
        items=items,
        subtotal=locked.subtotal_paise,
        credit=locked.credit_paise,
        payment_id=payment_id,
        order_id=locked.id,
        user_id=locked.created_by,
    )
    await apply_plan_limits(session, locked.org_id, plan, now)
    await audit.record(
        session,
        None,
        "billing.subscription_activate",
        "subscription",
        locked.org_id,
        {"plan": plan.code, "cycle": locked.billing_cycle, "previous": previous, "payment_id": payment_id},
        org_id=locked.org_id,
        actor_user_id=locked.created_by,
    )
    log.info("billing_order_fulfilled", org_id=str(locked.org_id), plan=plan.code, kind=locked.kind)
    return True


async def _issue_invoice(
    session: AsyncSession,
    *,
    org_id: uuid.UUID,
    status: str,
    reason: str,
    plan: Plan,
    cycle: str,
    period: tuple[datetime | None, datetime | None],
    items: list[dict[str, Any]],
    subtotal: int,
    credit: int = 0,
    payment_id: str | None,
    order_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
) -> Invoice:
    org = await session.get(Organization, org_id)
    email = None
    if user_id:
        u = await session.get(User, user_id)
        email = u.email if u else None
    if email is None:
        email = await session.scalar(
            select(User.email)
            .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
            .where(OrganizationMembership.org_id == org_id, OrganizationMembership.role == OrgRole.owner)
            .limit(1)
        )
    tax = gst(subtotal - credit)
    inv = Invoice(
        org_id=org_id,
        number=await _invoice_number(session),
        status=status,
        reason=reason,
        plan_code=plan.code,
        billing_cycle=cycle,
        period_start=period[0],
        period_end=period[1],
        line_items=items,
        subtotal_paise=subtotal,
        credit_paise=credit,
        tax_paise=tax,
        total_paise=subtotal - credit + tax,
        currency=get_settings().billing_currency,
        billed_to={"organization": org.name if org else "", "email": email or ""},
        gateway_payment_id=payment_id,
        order_id=order_id,
        issued_at=utcnow(),
    )
    session.add(inv)
    await session.flush()
    return inv


# --------------------------------------------------------------------------- mock checkout + webhooks


async def mock_pay(
    session: AsyncSession, ctx: TenantCtx, gateway_order_id: str, method: str, outcome: str
) -> dict[str, Any]:
    """Stands in for the Razorpay Checkout popup: the customer pays (or the payment fails).

    Returns exactly what Checkout hands the browser, and queues the webhook Razorpay would send.
    """
    order = await _order_by_gateway_id(session, gateway_order_id, lock=True)
    if order.status == ORDER_PAID:
        raise ConflictError("This order is already paid", code="order_paid")
    gw = get_gateway()
    order.payment_method = method
    order.attempts += 1
    if outcome == "success":
        payment_id, signature = gw.complete_checkout(order.gateway_order_id)
        hook = gw.webhook(
            "payment.captured",
            order_id=order.gateway_order_id,
            payment_id=payment_id,
            amount=order.total_paise,
            currency=order.currency,
            method=method,
        )
        enqueue(
            session,
            "billing.deliver_webhook",
            body=hook.body.decode(),
            signature=hook.signature,
            event_id=hook.event_id,
        )
        return {
            "razorpay_payment_id": payment_id,
            "razorpay_order_id": order.gateway_order_id,
            "razorpay_signature": signature,
        }
    error = "Payment declined by the bank (simulated failure)"
    payment_id = "pay_failed_" + secrets.token_hex(5)
    order.status, order.last_error = ORDER_ATTEMPTED, error
    hook = gw.webhook(
        "payment.failed",
        order_id=order.gateway_order_id,
        payment_id=payment_id,
        amount=order.total_paise,
        currency=order.currency,
        method=method,
        error=error,
    )
    enqueue(
        session, "billing.deliver_webhook", body=hook.body.decode(), signature=hook.signature, event_id=hook.event_id
    )
    await audit.record(session, ctx, "billing.payment_failed", "billing_order", order.id, {"method": method})
    return {
        "error": {
            "code": "BAD_REQUEST_ERROR",
            "description": error,
            "source": "bank",
            "reason": "payment_failed",
            "metadata": {"order_id": order.gateway_order_id, "payment_id": payment_id},
        }
    }


async def handle_webhook(body: bytes, signature: str | None, event_id: str | None) -> str:
    """Razorpay webhook receiver: signature check, idempotency, then fulfil or record the failure."""
    if not signature or not verify_webhook_signature(body, signature, get_settings().razorpay_webhook_secret):
        raise AuthenticationError("Invalid webhook signature", code="webhook_signature_invalid")
    try:
        event = json.loads(body)
        kind = str(event["event"])
        payment = event["payload"]["payment"]["entity"]
    except (ValueError, KeyError, TypeError) as e:
        raise ValidationFailedError("Malformed webhook payload") from e
    event_id = event_id or f"{kind}:{payment.get('id')}"
    async with system_session() as s:
        if await s.scalar(
            select(func.count()).select_from(BillingEvent).where(BillingEvent.gateway_event_id == event_id)
        ):
            return "duplicate"
        try:
            order = await _order_by_gateway_id(s, str(payment.get("order_id")), lock=True)
        except NotFoundError:
            s.add(BillingEvent(gateway_event_id=event_id, event_type=kind, outcome="unknown_order"))
            return "unknown_order"
        outcome = "ignored"
        if kind == "payment.captured":
            if int(payment.get("amount", -1)) != order.total_paise:
                outcome = "amount_mismatch"
                log.error("billing_webhook_amount_mismatch", order=order.gateway_order_id)
            else:
                done = await fulfil_order(
                    s, order, payment_id=str(payment["id"]), method=str(payment.get("method", "card"))
                )
                outcome = "fulfilled" if done else "already_paid"
        elif kind == "payment.failed":
            if order.status != ORDER_PAID:
                order.status = ORDER_ATTEMPTED
                order.last_error = str(payment.get("error_description") or "Payment failed")[:300]
            outcome = "failure_recorded"
        s.add(BillingEvent(gateway_event_id=event_id, event_type=kind, org_id=order.org_id, outcome=outcome))
        try:
            await s.flush()
        except IntegrityError:  # the same event processed concurrently
            await s.rollback()
            return "duplicate"
    return outcome


@job("billing.deliver_webhook")
async def deliver_webhook(body: str, signature: str, event_id: str) -> str:
    """The mock gateway's server-to-server webhook delivery (runs after the checkout transaction)."""
    return await handle_webhook(body.encode(), signature, event_id)


# --------------------------------------------------------------------------- plan changes


async def change_plan(session: AsyncSession, ctx: TenantCtx, plan_code: str, cycle: Cycle) -> SubscriptionOut:
    """Schedule a downgrade (or a move to Free) for the end of the current paid period."""
    try:
        target = get_plan(plan_code)
    except KeyError as e:
        raise NotFoundError("Unknown plan") from e
    if not target.self_serve:
        raise ValidationFailedError(f"The {target.name} plan is arranged with sales", code="not_purchasable")
    sub = await get_subscription(session, ctx.org_id, lock=True)
    if target.code == FREE_PLAN:
        return await cancel(session, ctx)
    if sub.status != ACTIVE:
        raise ConflictError("Choose a paid plan through checkout", code="checkout_required")
    current = get_plan(sub.plan_code)
    if target.code == current.code and cycle == sub.billing_cycle:
        raise ConflictError("That is your current plan", code="already_on_plan")
    if target.rank > current.rank or (target.code == current.code and cycle == "yearly"):
        raise ConflictError("Upgrades are paid now through checkout", code="checkout_required")
    sub.pending_plan_code, sub.pending_cycle, sub.cancel_at_period_end = target.code, cycle, False
    await audit.record(
        session, ctx, "billing.plan_change_schedule", "subscription", ctx.org_id, {"plan": target.code, "cycle": cycle}
    )
    await session.flush()
    return await subscription_view(session, ctx)


async def cancel(session: AsyncSession, ctx: TenantCtx) -> SubscriptionOut:
    sub = await get_subscription(session, ctx.org_id, lock=True)
    if sub.status == ACTIVE:
        sub.cancel_at_period_end, sub.pending_plan_code, sub.pending_cycle = True, None, None
        detail = "at_period_end"
    elif sub.status in (TRIALING, PAST_DUE):
        await _to_free(session, sub, reason="cancelled", actor=ctx.user_id)
        detail = "immediately"
    else:
        raise ConflictError("There is no paid subscription to cancel", code="nothing_to_cancel")
    await audit.record(session, ctx, "billing.subscription_cancel", "subscription", ctx.org_id, {"when": detail})
    await session.flush()
    return await subscription_view(session, ctx)


async def resume(session: AsyncSession, ctx: TenantCtx) -> SubscriptionOut:
    sub = await get_subscription(session, ctx.org_id, lock=True)
    if sub.status != ACTIVE or not (sub.cancel_at_period_end or sub.pending_plan_code):
        raise ConflictError("Nothing to resume", code="nothing_to_resume")
    sub.cancel_at_period_end, sub.pending_plan_code, sub.pending_cycle = False, None, None
    await audit.record(session, ctx, "billing.subscription_resume", "subscription", ctx.org_id)
    await session.flush()
    return await subscription_view(session, ctx)


async def _to_free(session: AsyncSession, sub: Subscription, *, reason: str, actor: uuid.UUID | None = None) -> None:
    now = utcnow()
    previous = sub.plan_code
    sub.plan_code, sub.status, sub.billing_cycle = FREE_PLAN, FREE, "monthly"
    sub.current_period_start, sub.current_period_end = now, period_end(now, "monthly")
    sub.trial_ends_at = sub.past_due_since = sub.last_charge_attempt_at = None
    sub.cancel_at_period_end, sub.pending_plan_code, sub.pending_cycle = False, None, None
    await apply_plan_limits(session, sub.org_id, get_plan(FREE_PLAN), now)
    await audit.record(
        session,
        None,
        "billing.downgrade_to_free",
        "subscription",
        sub.org_id,
        {"reason": reason, "previous_plan": previous},
        org_id=sub.org_id,
        actor_user_id=actor,
    )


# --------------------------------------------------------------------------- renewals


async def _charge_renewal(session: AsyncSession, sub: Subscription, plan: Plan, cycle: str, now: datetime) -> str:
    """Charge the saved method for the next period (plus last period's overage)."""
    old_plan = get_plan(sub.plan_code)
    used = 0
    over = 0
    if sub.status in (ACTIVE, PAST_DUE) and sub.current_period_end is not None:
        used = await tokens_used_since(session, sub.org_id, sub.current_period_start, sub.current_period_end)
        over = overage_paise(old_plan, used)
    subtotal = plan.price(cycle) + over
    items: list[dict[str, Any]] = [{"description": f"{plan.name} plan, {cycle}", "amount_paise": plan.price(cycle)}]
    if over:
        items.append(
            {
                "description": f"Token overage: {used - (old_plan.included_tokens or 0):,} tokens above the "
                f"{(old_plan.included_tokens or 0):,} included",
                "amount_paise": over,
            }
        )
    result = await get_gateway().charge_saved_method(
        token=sub.payment_method_token,
        amount=subtotal + gst(subtotal),
        currency=get_settings().billing_currency,
        receipt=f"renewal-{sub.org_id}",
        force_fail=sub.mock_fail_next_charge,
    )
    sub.last_charge_attempt_at = now
    sub.mock_fail_next_charge = False
    if result.success:
        start = sub.current_period_end if sub.status == ACTIVE and sub.current_period_end else now
        end = period_end(start, cycle)
        await _issue_invoice(
            session,
            org_id=sub.org_id,
            status="paid",
            reason="renewal",
            plan=plan,
            cycle=cycle,
            period=(start, end),
            items=items,
            subtotal=subtotal,
            payment_id=result.payment_id,
        )
        sub.plan_code, sub.billing_cycle, sub.status = plan.code, cycle, ACTIVE
        sub.current_period_start, sub.current_period_end = start, end
        sub.pending_plan_code = sub.pending_cycle = None
        sub.past_due_since = None
        await apply_plan_limits(session, sub.org_id, plan, start)
        await audit.record(
            session,
            None,
            "billing.renewal_paid",
            "subscription",
            sub.org_id,
            {"plan": plan.code, "cycle": cycle, "overage_paise": over},
            org_id=sub.org_id,
        )
        return "renewed"
    await _issue_invoice(
        session,
        org_id=sub.org_id,
        status="failed",
        reason="renewal",
        plan=plan,
        cycle=cycle,
        period=(sub.current_period_end, None),
        items=items,
        subtotal=subtotal,
        payment_id=result.payment_id,
    )
    first_failure = sub.status != PAST_DUE
    sub.status = PAST_DUE
    sub.past_due_since = sub.past_due_since or now
    await audit.record(
        session,
        None,
        "billing.renewal_failed",
        "subscription",
        sub.org_id,
        {"error": result.error, "first_failure": first_failure},
        org_id=sub.org_id,
    )
    return "payment_failed"


async def process_org_renewal(org_id: uuid.UUID, now: datetime | None = None) -> str:
    """Advance one organization's subscription if its period (or grace) has ended."""
    now = now or utcnow()
    grace = timedelta(days=get_settings().billing_grace_days)
    async with system_session() as s:
        sub = await get_subscription(s, org_id, lock=True)
        end = sub.current_period_end
        due = end is not None and end <= now
        if sub.status == TRIALING and due:
            await _to_free(s, sub, reason="trial_ended")
            return "trial_ended"
        if sub.status == FREE and due:  # monthly allowance reset
            assert end is not None
            sub.current_period_start, sub.current_period_end = end, period_end(end, "monthly")
            await apply_plan_limits(s, org_id, get_plan(FREE_PLAN), end)
            return "free_period_reset"
        if sub.status == ACTIVE and due:
            if sub.cancel_at_period_end:
                await _to_free(s, sub, reason="cancelled")
                return "cancelled"
            plan = get_plan(sub.pending_plan_code or sub.plan_code)
            cycle = sub.pending_cycle or sub.billing_cycle
            if not plan.is_paid and plan.self_serve:
                await _to_free(s, sub, reason="downgraded")
                return "downgraded"
            if not plan.self_serve:  # contract plan (e.g. Enterprise): invoiced offline, period rolls over
                assert end is not None
                sub.current_period_start, sub.current_period_end = end, period_end(end, cycle)
                await apply_plan_limits(s, org_id, plan, end)
                return "contract_extended"
            return await _charge_renewal(s, sub, plan, cycle, now)
        if sub.status == PAST_DUE:
            if sub.past_due_since and sub.past_due_since + grace <= now:
                await _to_free(s, sub, reason="payment_failed")
                return "expired"
            if sub.last_charge_attempt_at is None or now - sub.last_charge_attempt_at >= RETRY_INTERVAL:
                plan = get_plan(sub.pending_plan_code or sub.plan_code)
                return await _charge_renewal(s, sub, plan, sub.pending_cycle or sub.billing_cycle, now)
        return "noop"


@job("billing.process_renewals")
async def process_renewals(now: str | None = None) -> dict[str, int]:
    """Hourly (Celery beat): trial ends, renewals, retries, grace expiry, Free allowance resets."""
    at = datetime.fromisoformat(now) if now else datetime.now(UTC)
    async with system_session() as s:
        org_ids = list(
            (
                await s.execute(
                    select(Subscription.org_id).where(
                        (Subscription.current_period_end <= at) | (Subscription.status == PAST_DUE)
                    )
                )
            ).scalars()
        )
    counts: dict[str, int] = {}
    for org_id in org_ids:
        try:
            outcome = await process_org_renewal(org_id, at)
        except Exception:
            log.exception("billing_renewal_failed", org_id=str(org_id))
            outcome = "error"
        counts[outcome] = counts.get(outcome, 0) + 1
    if org_ids:
        log.info("billing_renewals_processed", **counts)
    return counts


# --------------------------------------------------------------------------- invoices


async def list_invoices(
    session: AsyncSession, ctx: TenantCtx, *, limit: int, cursor: str | None
) -> tuple[list[Invoice], str | None]:
    stmt = select(Invoice).where(Invoice.org_id == ctx.org_id)
    rows = list((await session.execute(paginate_query(stmt, Invoice, limit=limit, cursor=cursor))).scalars())
    return build_page(rows, limit)


async def get_invoice(session: AsyncSession, ctx: TenantCtx, invoice_id: uuid.UUID) -> InvoiceDetail:
    inv = await session.get(Invoice, invoice_id)
    if inv is None or inv.org_id != ctx.org_id:
        raise NotFoundError("Invoice not found")
    return InvoiceDetail(
        **InvoiceOut.model_validate(inv).model_dump(),
        line_items=inv.line_items,
        billed_to=inv.billed_to,
        seller=SELLER,
    )
