import { describe, expect, it } from "vitest";
import { roleCan } from "@/lib/auth";
import type { Plan, Subscription } from "@/lib/types";
import { daysUntil, formatLimit, formatPaise, meterPercent } from "./money";
import { planAction } from "./plan-action";

const plan = (code: string, rank: number, monthly: number, selfServe = true): Plan => ({
  code,
  name: code[0].toUpperCase() + code.slice(1),
  description: "",
  rank,
  monthly_paise: monthly,
  yearly_paise: monthly * 10,
  seats: 3,
  workspaces: 1,
  included_tokens: 1000,
  token_hard_cap: 1000,
  overage_paise_per_1k_tokens: null,
  requests_per_minute: 30,
  features: [],
  self_serve: selfServe,
});
const FREE = plan("free", 0, 0);
const STARTER = plan("starter", 1, 299_900);
const BUSINESS = plan("business", 2, 999_900);
const ENTERPRISE = plan("enterprise", 3, 0, false);

const sub = (p: Plan, status: string, cycle: "monthly" | "yearly" = "monthly") =>
  ({ plan: p, effective_plan: p, status, billing_cycle: cycle }) as unknown as Subscription;

describe("money formatting", () => {
  it("formats integer paise as rupees", () => {
    expect(formatPaise(299_900)).toBe("₹2,999");
    expect(formatPaise(353_882)).toBe("₹3,538.82");
    expect(formatPaise(9_999_000)).toBe("₹99,990");
    expect(formatPaise(null)).toBe("—");
  });

  it("formats limits and meters", () => {
    expect(formatLimit(null)).toBe("Unlimited");
    expect(formatLimit(2_000_000, "tokens")).toBe("2M tokens");
    expect(formatLimit(200_000)).toBe("200k");
    expect(meterPercent(50, 200)).toBe(25);
    expect(meterPercent(500, 200)).toBe(100);
    expect(meterPercent(5, null)).toBeNull();
    expect(daysUntil("2026-01-03T00:00:00Z", Date.parse("2026-01-01T12:00:00Z"))).toBe(2);
  });
});

describe("plan card actions", () => {
  it("trial and free organizations buy through checkout", () => {
    expect(planAction(STARTER, "monthly", sub(BUSINESS, "trialing")).kind).toBe("checkout");
    expect(planAction(BUSINESS, "monthly", sub(BUSINESS, "trialing")).kind).toBe("checkout");
    expect(planAction(FREE, "monthly", sub(BUSINESS, "trialing")).kind).toBe("cancel");
    expect(planAction(FREE, "monthly", sub(FREE, "free")).kind).toBe("current");
  });

  it("active plans upgrade now and downgrade at period end", () => {
    const s = sub(STARTER, "active");
    expect(planAction(STARTER, "monthly", s).kind).toBe("current");
    expect(planAction(STARTER, "yearly", s).kind).toBe("checkout"); // monthly → yearly is an upgrade
    expect(planAction(BUSINESS, "monthly", s).kind).toBe("checkout");
    expect(planAction(FREE, "monthly", s).kind).toBe("cancel");
    expect(planAction(STARTER, "monthly", sub(BUSINESS, "active")).kind).toBe("schedule");
    expect(planAction(STARTER, "monthly", sub(STARTER, "active", "yearly")).kind).toBe("schedule");
  });

  it("past-due subscriptions can pay now; enterprise is sales-assisted", () => {
    expect(planAction(STARTER, "monthly", sub(STARTER, "past_due"))).toEqual({
      kind: "checkout",
      label: "Pay now",
    });
    expect(planAction(ENTERPRISE, "monthly", sub(STARTER, "active")).kind).toBe("sales");
    expect(planAction(ENTERPRISE, "monthly", sub(ENTERPRISE, "active")).kind).toBe("current");
  });
});

describe("billing permissions mirror the API", () => {
  it("only owners manage billing; admins can view it", () => {
    expect(roleCan("owner", "billing:manage")).toBe(true);
    expect(roleCan("admin", "billing:read")).toBe(true);
    expect(roleCan("admin", "billing:manage")).toBe(false);
    expect(roleCan("member", "billing:read")).toBe(false);
  });
});
