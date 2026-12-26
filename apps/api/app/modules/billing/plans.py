"""Plan catalog: prices, limits and features.

Amounts are integers in paise (1 INR = 100 paise), exclusive of GST. ``None`` means unlimited.
Yearly plans cost ten monthly payments (two months free). Changing the catalog changes what new
checkouts charge and what every organization on the plan is allowed; existing paid periods keep
running until they renew.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Cycle = Literal["monthly", "yearly"]
Feature = Literal["agents", "integrations", "evaluations"]
ALL_FEATURES: tuple[Feature, ...] = ("agents", "integrations", "evaluations")


@dataclass(frozen=True)
class Plan:
    code: str
    name: str
    description: str
    rank: int  # ordering for upgrade / downgrade decisions
    monthly_paise: int
    seats: int | None
    workspaces: int | None
    included_tokens: int | None  # per billing period
    token_hard_cap: int | None  # requests are refused above this (spend protection)
    overage_paise_per_1k_tokens: int | None  # billed at renewal for tokens above included_tokens
    requests_per_minute: int
    features: frozenset[Feature] = field(default_factory=frozenset)
    self_serve: bool = True  # purchasable through checkout (Enterprise is assigned by the platform)

    @property
    def is_paid(self) -> bool:
        return self.monthly_paise > 0

    def price(self, cycle: str) -> int:
        return self.monthly_paise * (10 if cycle == "yearly" else 1)

    def has(self, feature: Feature) -> bool:
        return feature in self.features


PLANS: dict[str, Plan] = {
    p.code: p
    for p in (
        Plan(
            code="free",
            name="Free",
            description="Try cited chat over your documents with a small team.",
            rank=0,
            monthly_paise=0,
            seats=3,
            workspaces=1,
            included_tokens=200_000,
            token_hard_cap=200_000,
            overage_paise_per_1k_tokens=None,
            requests_per_minute=30,
        ),
        Plan(
            code="starter",
            name="Starter",
            description="Agents and evaluations for a growing team.",
            rank=1,
            monthly_paise=299_900,
            seats=10,
            workspaces=3,
            included_tokens=2_000_000,
            token_hard_cap=2_000_000,
            overage_paise_per_1k_tokens=None,
            requests_per_minute=120,
            features=frozenset({"agents", "evaluations"}),
        ),
        Plan(
            code="business",
            name="Business",
            description="Everything, including MCP and HTTP integrations, with pay-as-you-go overage.",
            rank=2,
            monthly_paise=999_900,
            seats=50,
            workspaces=None,
            included_tokens=10_000_000,
            token_hard_cap=30_000_000,
            overage_paise_per_1k_tokens=10,  # Rs 0.10 per 1,000 tokens above the allowance
            requests_per_minute=600,
            features=frozenset(ALL_FEATURES),
        ),
        Plan(
            code="enterprise",
            name="Enterprise",
            description="Unlimited usage, custom contract. Contact sales.",
            rank=3,
            monthly_paise=0,  # invoiced offline under contract
            seats=None,
            workspaces=None,
            included_tokens=None,
            token_hard_cap=None,
            overage_paise_per_1k_tokens=None,
            requests_per_minute=3000,
            features=frozenset(ALL_FEATURES),
            self_serve=False,
        ),
    )
}

TRIAL_PLAN = "business"
FREE_PLAN = "free"


def get_plan(code: str) -> Plan:
    try:
        return PLANS[code]
    except KeyError:
        raise KeyError(f"Unknown plan {code}") from None


def cheapest_plan_with(feature: Feature) -> Plan:
    return min((p for p in PLANS.values() if p.has(feature) and p.self_serve), key=lambda p: p.rank)
