from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request

from app.core.context import TenantCtx, UserCtx
from app.core.errors import NotFoundError
from app.core.pagination import Page
from app.core.permissions import OrgPerm
from app.modules.auth.deps import CurrentUser, DbSession, require_org_perm
from app.modules.auth.models import User
from app.modules.billing import platform, service
from app.modules.billing.gateway import get_gateway
from app.modules.billing.schemas import (
    AssignPlanIn,
    ChangePlanIn,
    CheckoutIn,
    CheckoutOut,
    ExtendTrialIn,
    InvoiceDetail,
    InvoiceOut,
    MockPayIn,
    PlanOut,
    PlatformOrg,
    PlatformOverview,
    SimulateIn,
    SubscriptionOut,
    VerifyIn,
)

router = APIRouter(prefix="/billing", tags=["billing"])
Reader = Annotated[TenantCtx, Depends(require_org_perm(OrgPerm.BILLING_READ))]
Manager = Annotated[TenantCtx, Depends(require_org_perm(OrgPerm.BILLING_MANAGE))]


async def _platform_admin(user: CurrentUser, session: DbSession) -> UserCtx:
    """Platform owner only. Others get 404 so the console's existence is not revealed."""
    row = await session.get(User, user.user_id)
    if row is None or not row.is_platform_admin:
        raise NotFoundError()
    return user


PlatformAdmin = Annotated[UserCtx, Depends(_platform_admin)]


@router.get("/plans", response_model=list[PlanOut])
async def plans() -> list[PlanOut]:
    return service.list_plans()


@router.get("/subscription", response_model=SubscriptionOut)
async def subscription(ctx: Reader, session: DbSession) -> SubscriptionOut:
    return await service.subscription_view(session, ctx)


@router.post("/checkout", response_model=CheckoutOut)
async def checkout(body: CheckoutIn, ctx: Manager, session: DbSession) -> CheckoutOut:
    return await service.create_checkout(session, ctx, body.plan_code, body.billing_cycle)


@router.post("/checkout/verify", response_model=SubscriptionOut)
async def verify(body: VerifyIn, ctx: Manager, session: DbSession) -> SubscriptionOut:
    return await service.verify_checkout(
        session, ctx, body.razorpay_order_id, body.razorpay_payment_id, body.razorpay_signature
    )


@router.post("/mock-razorpay/pay")
async def mock_razorpay_pay(body: MockPayIn, ctx: Manager, session: DbSession) -> dict[str, Any]:
    """TEST MODE: stands in for the Razorpay Checkout popup. Absent when a real gateway is configured."""
    if get_gateway().name != "mock":
        raise NotFoundError()
    return await service.mock_pay(session, ctx, body.razorpay_order_id, body.method, body.outcome)


@router.post("/subscription/change", response_model=SubscriptionOut)
async def change(body: ChangePlanIn, ctx: Manager, session: DbSession) -> SubscriptionOut:
    return await service.change_plan(session, ctx, body.plan_code, body.billing_cycle)


@router.post("/subscription/cancel", response_model=SubscriptionOut)
async def cancel(ctx: Manager, session: DbSession) -> SubscriptionOut:
    return await service.cancel(session, ctx)


@router.post("/subscription/resume", response_model=SubscriptionOut)
async def resume(ctx: Manager, session: DbSession) -> SubscriptionOut:
    return await service.resume(session, ctx)


@router.get("/invoices", response_model=Page[InvoiceOut])
async def invoices(
    ctx: Reader,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: str | None = None,
) -> Page[InvoiceOut]:
    items, nxt = await service.list_invoices(session, ctx, limit=limit, cursor=cursor)
    return Page(items=[InvoiceOut.model_validate(i) for i in items], next_cursor=nxt)


@router.get("/invoices/{invoice_id}", response_model=InvoiceDetail)
async def invoice(invoice_id: uuid.UUID, ctx: Reader, session: DbSession) -> InvoiceDetail:
    return await service.get_invoice(session, ctx, invoice_id)


@router.post("/webhooks/razorpay")
async def razorpay_webhook(
    request: Request,
    x_razorpay_signature: Annotated[str | None, Header()] = None,
    x_razorpay_event_id: Annotated[str | None, Header()] = None,
) -> dict[str, str]:
    """Gateway → server. No user auth: authenticity comes from the HMAC signature over the raw body."""
    body = await request.body()
    outcome = await service.handle_webhook(body, x_razorpay_signature, x_razorpay_event_id)
    return {"status": "ok", "outcome": outcome}


# --- platform owner console ---------------------------------------------------------------------


@router.get("/platform/overview", response_model=PlatformOverview)
async def platform_overview(_: PlatformAdmin) -> PlatformOverview:
    return await platform.overview()


@router.get("/platform/orgs", response_model=list[PlatformOrg])
async def platform_orgs(_: PlatformAdmin) -> list[PlatformOrg]:
    return await platform.list_orgs()


@router.post("/platform/orgs/{org_id}/assign-plan", status_code=204)
async def platform_assign(org_id: uuid.UUID, body: AssignPlanIn, admin: PlatformAdmin) -> None:
    await platform.assign_plan(admin.user_id, org_id, body.plan_code, body.billing_cycle, body.months)


@router.post("/platform/orgs/{org_id}/extend-trial", status_code=204)
async def platform_extend_trial(org_id: uuid.UUID, body: ExtendTrialIn, admin: PlatformAdmin) -> None:
    await platform.extend_trial(admin.user_id, org_id, body.days)


@router.post("/platform/orgs/{org_id}/simulate")
async def platform_simulate(org_id: uuid.UUID, body: SimulateIn, admin: PlatformAdmin) -> dict[str, str]:
    return {"outcome": await platform.simulate(admin.user_id, org_id, body.action)}
