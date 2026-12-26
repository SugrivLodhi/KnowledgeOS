"""Platform-owner console: revenue across all customer organizations and support actions.

These functions read across tenants, so they use the owner-role ``system_session`` and are reachable
only by users with ``users.is_platform_admin`` (granted from the CLI, never through the API).
Every action is audited in the affected organization's audit log.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.db import system_session, utcnow
from app.core.errors import ConflictError, NotFoundError, ValidationFailedError
from app.modules.audit import service as audit
from app.modules.billing import service as billing
from app.modules.billing.models import ACTIVE, PAST_DUE, TRIALING, Invoice, Subscription
from app.modules.billing.plans import Cycle, get_plan
from app.modules.billing.schemas import PlatformOrg, PlatformOverview
from app.modules.orgs.models import Organization, OrganizationMembership


def _mrr(sub: Subscription) -> int:
    """Monthly recurring revenue (net of GST) of a paying subscription."""
    if sub.status not in (ACTIVE, PAST_DUE):
        return 0
    plan = get_plan(sub.plan_code)
    return billing.monthly_equivalent(plan, sub.billing_cycle) if plan.self_serve else 0


async def overview() -> PlatformOverview:
    since = utcnow() - timedelta(days=30)
    async with system_session() as s:
        subs = list((await s.execute(select(Subscription))).scalars())
        orgs = int(await s.scalar(select(func.count()).select_from(Organization)) or 0)
        revenue = int(
            await s.scalar(
                select(func.coalesce(func.sum(Invoice.subtotal_paise - Invoice.credit_paise), 0)).where(
                    Invoice.status == "paid", Invoice.issued_at >= since
                )
            )
            or 0
        )
        failed = int(
            await s.scalar(
                select(func.count()).select_from(Invoice).where(Invoice.status == "failed", Invoice.issued_at >= since)
            )
            or 0
        )
    by_status: dict[str, int] = {}
    by_plan: dict[str, int] = {}
    for sub in subs:
        by_status[sub.status] = by_status.get(sub.status, 0) + 1
        by_plan[sub.plan_code] = by_plan.get(sub.plan_code, 0) + 1
    mrr = sum(_mrr(sub) for sub in subs)
    return PlatformOverview(
        organizations=orgs,
        by_status=by_status,
        by_plan=by_plan,
        mrr_paise=mrr,
        arr_paise=mrr * 12,
        revenue_30d_paise=revenue,
        failed_payments_30d=failed,
    )


async def list_orgs(limit: int = 200) -> list[PlatformOrg]:
    async with system_session() as s:
        rows = (
            await s.execute(
                select(Organization, Subscription)
                .join(Subscription, Subscription.org_id == Organization.id, isouter=True)
                .order_by(Organization.created_at.desc())
                .limit(limit)
            )
        ).all()
        seat_counts = dict(
            (
                await s.execute(
                    select(OrganizationMembership.org_id, func.count()).group_by(OrganizationMembership.org_id)
                )
            ).all()
        )
        out: list[PlatformOrg] = []
        for org, sub in rows:
            if sub is None:
                sub = await billing.get_subscription(s, org.id)
            last = (
                await s.execute(
                    select(Invoice).where(Invoice.org_id == org.id).order_by(Invoice.issued_at.desc()).limit(1)
                )
            ).scalar_one_or_none()
            out.append(
                PlatformOrg(
                    org_id=org.id,
                    name=org.name,
                    created_at=org.created_at,
                    plan_code=sub.plan_code,
                    status=sub.status,
                    billing_cycle=sub.billing_cycle,
                    current_period_end=sub.current_period_end,
                    trial_ends_at=sub.trial_ends_at,
                    seats_used=int(seat_counts.get(org.id, 0)),
                    mrr_paise=_mrr(sub),
                    last_invoice=(
                        {
                            "number": last.number,
                            "status": last.status,
                            "total_paise": last.total_paise,
                            "issued_at": last.issued_at.isoformat(),
                        }
                        if last
                        else None
                    ),
                    mock_fail_next_charge=sub.mock_fail_next_charge,
                )
            )
    return out


async def _locked_sub(s: Any, org_id: uuid.UUID) -> Subscription:
    if await s.get(Organization, org_id) is None:
        raise NotFoundError("Organization not found")
    return await billing.get_subscription(s, org_id, lock=True)


async def assign_plan(actor: uuid.UUID, org_id: uuid.UUID, plan_code: str, cycle: Cycle, months: int) -> None:
    """Sales-assisted / complimentary plan (e.g. Enterprise): active without a gateway charge."""
    try:
        plan = get_plan(plan_code)
    except KeyError as e:
        raise NotFoundError("Unknown plan") from e
    now = utcnow()
    async with system_session() as s:
        sub = await _locked_sub(s, org_id)
        previous = sub.plan_code
        if not plan.is_paid and plan.self_serve:  # Free
            await billing._to_free(s, sub, reason="assigned_by_platform", actor=actor)
            return
        sub.plan_code, sub.billing_cycle, sub.status = plan.code, cycle, ACTIVE
        sub.current_period_start, sub.current_period_end = now, billing.add_months(now, months)
        sub.trial_ends_at = sub.past_due_since = sub.last_charge_attempt_at = None
        sub.pending_plan_code = sub.pending_cycle = None
        # Self-serve plans assigned this way renew at the end like any other (needs a payment method:
        # without one the renewal fails into the grace period). Contract plans roll over.
        sub.cancel_at_period_end = plan.self_serve and sub.payment_method_token is None
        await billing.apply_plan_limits(s, org_id, plan, now)
        await audit.record(
            s,
            None,
            "billing.plan_assign",
            "subscription",
            org_id,
            {"plan": plan.code, "previous_plan": previous, "months": months, "by": "platform_admin"},
            org_id=org_id,
            actor_user_id=actor,
        )


async def extend_trial(actor: uuid.UUID, org_id: uuid.UUID, days: int) -> None:
    async with system_session() as s:
        sub = await _locked_sub(s, org_id)
        if sub.status != TRIALING or sub.trial_ends_at is None:
            raise ConflictError("Organization is not on a trial", code="not_trialing")
        sub.trial_ends_at = sub.trial_ends_at + timedelta(days=days)
        sub.current_period_end = sub.trial_ends_at
        await audit.record(
            s,
            None,
            "billing.trial_extend",
            "subscription",
            org_id,
            {"days": days},
            org_id=org_id,
            actor_user_id=actor,
        )


async def simulate(actor: uuid.UUID, org_id: uuid.UUID, action: str) -> str:
    """Test mode only: make the period end *now* (and optionally decline the charge), then run the
    same renewal code the hourly job runs. Lets you watch renewals, failures and grace expiry."""
    if billing.get_gateway().name != "mock" or get_settings().environment == "production":
        raise ValidationFailedError("Simulation is available only with the mock gateway", code="mock_only")
    now = utcnow()
    async with system_session() as s:
        sub = await _locked_sub(s, org_id)
        if action == "end_grace":
            if sub.status != PAST_DUE or sub.past_due_since is None:
                raise ConflictError("Organization is not past due", code="not_past_due")
            sub.past_due_since = now - timedelta(days=get_settings().billing_grace_days, seconds=1)
        else:
            if sub.status == PAST_DUE:
                sub.last_charge_attempt_at = None  # retry now
            elif sub.current_period_end is not None:
                # shift the period so it ends now (keeps its length)
                length = sub.current_period_end - sub.current_period_start
                sub.current_period_end = now - timedelta(seconds=1)
                sub.current_period_start = sub.current_period_end - length
                if sub.trial_ends_at is not None:
                    sub.trial_ends_at = sub.current_period_end
            sub.mock_fail_next_charge = action == "fail"
        await audit.record(
            s,
            None,
            "billing.simulate",
            "subscription",
            org_id,
            {"action": action},
            org_id=org_id,
            actor_user_id=actor,
        )
    return await billing.process_org_renewal(org_id, now)
