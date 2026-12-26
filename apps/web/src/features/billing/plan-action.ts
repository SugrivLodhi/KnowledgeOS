import type { BillingCycle, Plan, Subscription } from "@/lib/types";

export type PlanAction =
  | { kind: "current"; label: string }
  | { kind: "checkout"; label: string }
  | { kind: "schedule"; label: string }
  | { kind: "cancel"; label: string }
  | { kind: "sales"; label: string };

/** Which button a plan card shows, mirroring the API's rules (it enforces them; this only guides). */
export function planAction(plan: Plan, cycle: BillingCycle, sub: Subscription): PlanAction {
  const current = sub.plan;
  const same = plan.code === current.code && (plan.monthly_paise === 0 || cycle === sub.billing_cycle);
  if (!plan.self_serve) {
    return same && sub.status === "active"
      ? { kind: "current", label: "Current plan" }
      : { kind: "sales", label: "Arranged by sales" };
  }
  if (sub.status === "free" || sub.status === "trialing") {
    if (plan.monthly_paise === 0) {
      return sub.status === "free"
        ? { kind: "current", label: "Current plan" }
        : { kind: "cancel", label: "End trial, use Free" };
    }
    return { kind: "checkout", label: `Choose ${plan.name}` };
  }
  if (sub.status === "past_due") {
    if (same) return { kind: "checkout", label: "Pay now" };
    if (plan.monthly_paise === 0) return { kind: "cancel", label: "Move to Free now" };
    return { kind: "checkout", label: `Choose ${plan.name}` };
  }
  // active paid plan
  if (same) return { kind: "current", label: "Current plan" };
  if (plan.monthly_paise === 0) return { kind: "cancel", label: "Cancel at period end" };
  const upgrade =
    plan.rank > current.rank ||
    (plan.code === current.code && sub.billing_cycle === "monthly" && cycle === "yearly");
  return upgrade
    ? { kind: "checkout", label: `Upgrade to ${plan.name}` }
    : { kind: "schedule", label: "Switch at period end" };
}
