"""Billing tables. Tenant-scoped (RLS) except ``billing_events``, the platform-level webhook ledger."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin, UUIDPkMixin

# Subscription.status
TRIALING, ACTIVE, PAST_DUE, FREE = "trialing", "active", "past_due", "free"
# BillingOrder.status (mirrors Razorpay order states)
ORDER_CREATED, ORDER_ATTEMPTED, ORDER_PAID = "created", "attempted", "paid"


class Subscription(TimestampMixin, Base):
    """One row per organization: the plan it is on and the current billing period."""

    __tablename__ = "subscriptions"
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True)
    plan_code: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    billing_cycle: Mapped[str] = mapped_column(String(10), nullable=False, default="monthly")
    current_period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    pending_plan_code: Mapped[str | None] = mapped_column(String(40))
    pending_cycle: Mapped[str | None] = mapped_column(String(10))
    past_due_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_charge_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Saved payment method from the last successful checkout (gateway token, never card data).
    payment_method_token: Mapped[str | None] = mapped_column(String(80))
    payment_method_label: Mapped[str | None] = mapped_column(String(80))
    # Test hook (mock gateway only): the next automatic charge is declined.
    mock_fail_next_charge: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class BillingOrder(UUIDPkMixin, TimestampMixin, Base):
    """A checkout attempt (a Razorpay order). Paid orders become invoices."""

    __tablename__ = "billing_orders"
    org_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    gateway_order_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    plan_code: Mapped[str] = mapped_column(String(40), nullable=False)
    billing_cycle: Mapped[str] = mapped_column(String(10), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # new | upgrade | renewal
    subtotal_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    credit_paise: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    tax_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=ORDER_CREATED)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    gateway_payment_id: Mapped[str | None] = mapped_column(String(64))
    payment_method: Mapped[str | None] = mapped_column(String(20))
    last_error: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Invoice(UUIDPkMixin, TimestampMixin, Base):
    __tablename__ = "invoices"
    org_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    number: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)  # paid | failed
    reason: Mapped[str] = mapped_column(String(20), nullable=False)  # new | upgrade | renewal
    plan_code: Mapped[str] = mapped_column(String(40), nullable=False)
    billing_cycle: Mapped[str] = mapped_column(String(10), nullable=False)
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    line_items: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    subtotal_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    credit_paise: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    tax_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    billed_to: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    gateway_payment_id: Mapped[str | None] = mapped_column(String(64))
    order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("billing_orders.id", ondelete="SET NULL"))
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BillingEvent(UUIDPkMixin, TimestampMixin, Base):
    """Processed gateway webhook events (idempotency ledger). Not tenant data: no RLS, system role only."""

    __tablename__ = "billing_events"
    gateway_event_id: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    org_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id", ondelete="SET NULL"))
    outcome: Mapped[str] = mapped_column(String(40), nullable=False)
