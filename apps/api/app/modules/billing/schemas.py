from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.billing.plans import Cycle


class PlanOut(BaseModel):
    code: str
    name: str
    description: str
    rank: int
    monthly_paise: int
    yearly_paise: int
    seats: int | None
    workspaces: int | None
    included_tokens: int | None
    token_hard_cap: int | None
    overage_paise_per_1k_tokens: int | None
    requests_per_minute: int
    features: list[str]
    self_serve: bool


class Meter(BaseModel):
    used: int
    limit: int | None


class TokenMeter(Meter):
    included: int | None
    estimated_overage_paise: int = 0


class SubscriptionOut(BaseModel):
    billing_enabled: bool
    gateway_mode: str
    plan: PlanOut
    effective_plan: PlanOut  # what is enforced now (Free once a subscription has lapsed)
    status: str
    billing_cycle: str
    current_period_start: datetime
    current_period_end: datetime | None
    trial_ends_at: datetime | None
    trial_days_left: int | None
    cancel_at_period_end: bool
    pending_plan: PlanOut | None
    pending_cycle: str | None
    past_due_since: datetime | None
    grace_ends_at: datetime | None
    payment_method_label: str | None
    tokens: TokenMeter
    seats: Meter
    workspaces: Meter
    features: dict[str, bool]
    gst_percent: int
    currency: str


class CheckoutIn(BaseModel):
    plan_code: str = Field(max_length=40)
    billing_cycle: Cycle = "monthly"


class Breakdown(BaseModel):
    subtotal_paise: int
    credit_paise: int
    tax_paise: int
    total_paise: int
    gst_percent: int


class CheckoutOut(BaseModel):
    """What the browser needs to open Razorpay Checkout (key, order, amount, prefill)."""

    order_id: uuid.UUID
    gateway_order_id: str | None  # None when credit covered the whole amount (already fulfilled)
    key_id: str
    amount: int
    currency: str
    kind: str
    plan: PlanOut
    billing_cycle: str
    breakdown: Breakdown
    prefill: dict[str, str]
    gateway_mode: str
    fulfilled: bool = False


class VerifyIn(BaseModel):
    razorpay_order_id: str = Field(max_length=64)
    razorpay_payment_id: str = Field(max_length=64)
    razorpay_signature: str = Field(max_length=128)


class MockPayIn(BaseModel):
    razorpay_order_id: str = Field(max_length=64)
    method: Literal["card", "upi", "netbanking"] = "card"
    outcome: Literal["success", "failure"] = "success"


class ChangePlanIn(BaseModel):
    plan_code: str = Field(max_length=40)
    billing_cycle: Cycle = "monthly"


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    number: str
    status: str
    reason: str
    plan_code: str
    billing_cycle: str
    period_start: datetime | None
    period_end: datetime | None
    subtotal_paise: int
    credit_paise: int
    tax_paise: int
    total_paise: int
    currency: str
    gateway_payment_id: str | None
    issued_at: datetime


class InvoiceDetail(InvoiceOut):
    line_items: list[dict[str, Any]]
    billed_to: dict[str, Any]
    seller: dict[str, str]


# --- platform console ---------------------------------------------------------------------------


class PlatformOverview(BaseModel):
    organizations: int
    by_status: dict[str, int]
    by_plan: dict[str, int]
    mrr_paise: int
    arr_paise: int
    revenue_30d_paise: int  # net of GST, paid invoices
    failed_payments_30d: int


class PlatformOrg(BaseModel):
    org_id: uuid.UUID
    name: str
    created_at: datetime
    plan_code: str
    status: str
    billing_cycle: str
    current_period_end: datetime | None
    trial_ends_at: datetime | None
    seats_used: int
    mrr_paise: int
    last_invoice: dict[str, Any] | None
    mock_fail_next_charge: bool


class AssignPlanIn(BaseModel):
    plan_code: str = Field(max_length=40)
    billing_cycle: Cycle = "monthly"
    months: int = Field(default=12, ge=1, le=60)


class ExtendTrialIn(BaseModel):
    days: int = Field(default=7, ge=1, le=90)


class SimulateIn(BaseModel):
    action: Literal["renew", "fail", "end_grace"] = "renew"
