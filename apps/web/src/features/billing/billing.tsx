"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, FlaskConical, Receipt } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, PageHeader, PageSkeleton } from "@/components/ui/feedback";
import { Pager, useCursorPages } from "@/components/ui/pager";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useOrgKey } from "@/lib/queries";
import type { BillingCycle, Checkout, Invoice, Page, Plan, Subscription } from "@/lib/types";
import { cn, formatDate, formatNumber } from "@/lib/utils";
import { MockCheckoutDialog } from "./mock-checkout";
import { formatLimit, formatPaise, meterPercent } from "./money";
import { planAction } from "./plan-action";
import { usePlans, useSubscription } from "./queries";

const STATUS_LABEL: Record<
  string,
  { label: string; variant: "success" | "warning" | "destructive" | "secondary" }
> = {
  trialing: { label: "Trial", variant: "secondary" },
  active: { label: "Active", variant: "success" },
  past_due: { label: "Payment failed", variant: "destructive" },
  free: { label: "Free", variant: "secondary" },
};
const FEATURE_LABEL: Record<string, string> = {
  agents: "Agents (tools, approvals)",
  integrations: "MCP & HTTP integrations",
  evaluations: "Evaluations",
};

function Meter({
  label,
  used,
  limit,
  hint,
}: {
  label: string;
  used: number;
  limit: number | null;
  hint?: string;
}) {
  const pct = meterPercent(used, limit);
  return (
    <div className="grid gap-1.5">
      <div className="flex items-baseline justify-between gap-2 text-sm">
        <span className="font-medium">{label}</span>
        <span className="tabular-nums text-muted-foreground">
          {formatNumber(used)} / {formatLimit(limit)}
        </span>
      </div>
      {pct !== null && (
        <div
          className="h-2 overflow-hidden rounded-full bg-muted"
          role="meter"
          aria-label={label}
          aria-valuenow={used}
          aria-valuemin={0}
          aria-valuemax={limit ?? undefined}
        >
          <div
            className={cn(
              "h-full rounded-full",
              pct >= 90 ? "bg-destructive" : pct >= 75 ? "bg-amber-500" : "bg-primary",
            )}
            style={{ width: `${Math.max(pct, 2)}%` }}
          />
        </div>
      )}
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

function CurrentPlan({
  sub,
  canManage,
  refresh,
}: {
  sub: Subscription;
  canManage: boolean;
  refresh: () => void;
}) {
  const status = STATUS_LABEL[sub.status] ?? { label: sub.status, variant: "secondary" as const };
  const cancel = useMutation({
    mutationFn: () => api<Subscription>("/billing/subscription/cancel", { method: "POST" }),
    onSuccess: (s) => {
      toast.success(s.cancel_at_period_end ? "Plan will end at the period end" : "Moved to Free");
      refresh();
    },
  });
  const resume = useMutation({
    mutationFn: () => api<Subscription>("/billing/subscription/resume", { method: "POST" }),
    onSuccess: () => {
      toast.success("Subscription will renew as before");
      refresh();
    },
  });
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle>{sub.plan.name}</CardTitle>
          <Badge variant={status.variant}>{status.label}</Badge>
          {sub.status !== "free" && sub.status !== "trialing" && (
            <Badge variant="outline">{sub.billing_cycle}</Badge>
          )}
        </div>
        <CardDescription>{sub.plan.description}</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        {sub.status === "trialing" && (
          <p>
            Trial ends <strong>{formatDate(sub.trial_ends_at)}</strong> ({sub.trial_days_left} days left).
            Without a plan the organization moves to Free.
          </p>
        )}
        {sub.status === "active" && !sub.cancel_at_period_end && (
          <p>
            Renews <strong>{formatDate(sub.current_period_end)}</strong> for{" "}
            {formatPaise(
              (sub.pending_plan ?? sub.plan)[
                (sub.pending_cycle ?? sub.billing_cycle) === "yearly" ? "yearly_paise" : "monthly_paise"
              ],
            )}{" "}
            + GST
            {sub.tokens.estimated_overage_paise
              ? ` + ${formatPaise(sub.tokens.estimated_overage_paise)} overage so far`
              : ""}
            {sub.payment_method_label && <> · charged to {sub.payment_method_label}</>}.
          </p>
        )}
        {sub.pending_plan && (
          <p className="rounded-md bg-muted px-3 py-2">
            Switching to <strong>{sub.pending_plan.name}</strong> ({sub.pending_cycle}) on{" "}
            {formatDate(sub.current_period_end)}.
          </p>
        )}
        {sub.cancel_at_period_end && (
          <p className="rounded-md bg-muted px-3 py-2">
            Cancelled: {sub.plan.name} stays active until{" "}
            <strong>{formatDate(sub.current_period_end)}</strong>, then Free.
          </p>
        )}
        {sub.status === "past_due" && (
          <p role="alert" className="rounded-md bg-destructive/10 px-3 py-2 text-destructive">
            The renewal payment failed. We retry daily; features stay on until {formatDate(sub.grace_ends_at)}
            . Pay now below to keep {sub.plan.name}.
          </p>
        )}
        {sub.status === "free" && <p>Free plan, allowance resets {formatDate(sub.current_period_end)}.</p>}
        {canManage && (
          <div className="flex flex-wrap gap-2">
            {(sub.cancel_at_period_end || sub.pending_plan) && (
              <Button size="sm" variant="outline" loading={resume.isPending} onClick={() => resume.mutate()}>
                Keep current plan
              </Button>
            )}
            {sub.status === "active" && !sub.cancel_at_period_end && (
              <Button
                size="sm"
                variant="ghost"
                loading={cancel.isPending}
                onClick={() => window.confirm("Cancel at the end of the current period?") && cancel.mutate()}
              >
                Cancel subscription
              </Button>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function PlanCard({
  plan,
  cycle,
  sub,
  canManage,
  busy,
  onAction,
}: {
  plan: Plan;
  cycle: BillingCycle;
  sub: Subscription;
  canManage: boolean;
  busy: boolean;
  onAction: (plan: Plan, kind: string) => void;
}) {
  const action = planAction(plan, cycle, sub);
  const price = cycle === "yearly" ? plan.yearly_paise : plan.monthly_paise;
  const highlight = plan.code === sub.plan.code;
  return (
    <Card className={cn("flex flex-col", highlight && "border-primary ring-1 ring-primary")}>
      <CardHeader>
        <CardTitle>{plan.name}</CardTitle>
        <CardDescription>{plan.description}</CardDescription>
        <p className="pt-2 text-2xl font-semibold tabular-nums">
          {plan.self_serve ? formatPaise(price) : "Custom"}
          {plan.self_serve && plan.monthly_paise > 0 && (
            <span className="text-sm font-normal text-muted-foreground">
              {" "}
              /{cycle === "yearly" ? "year" : "month"} + GST
            </span>
          )}
        </p>
        {cycle === "yearly" && plan.monthly_paise > 0 && plan.self_serve && (
          <p className="text-xs text-emerald-700 dark:text-emerald-400">2 months free vs monthly</p>
        )}
      </CardHeader>
      <CardContent className="flex flex-1 flex-col gap-4">
        <ul className="grid gap-1.5 text-sm">
          <li>{formatLimit(plan.seats)} seats</li>
          <li>{formatLimit(plan.workspaces)} workspaces</li>
          <li>
            {formatLimit(plan.included_tokens, "tokens")} / period
            {plan.overage_paise_per_1k_tokens
              ? `, then ${formatPaise(plan.overage_paise_per_1k_tokens)} per 1k (cap ${formatLimit(plan.token_hard_cap)})`
              : ""}
          </li>
          <li>{plan.requests_per_minute} AI requests / minute</li>
          {Object.keys(FEATURE_LABEL).map((f) => (
            <li
              key={f}
              className={cn(
                "flex items-center gap-1.5",
                !plan.features.includes(f) && "text-muted-foreground line-through",
              )}
            >
              {plan.features.includes(f) && <Check className="size-3.5 text-emerald-600" aria-hidden />}
              {FEATURE_LABEL[f]}
            </li>
          ))}
        </ul>
        {canManage && (
          <Button
            className="mt-auto"
            variant={action.kind === "checkout" ? "default" : "outline"}
            disabled={busy || action.kind === "current" || action.kind === "sales"}
            onClick={() => onAction(plan, action.kind)}
          >
            {action.label}
          </Button>
        )}
      </CardContent>
    </Card>
  );
}

function Invoices() {
  const org = useOrgKey();
  const pages = useCursorPages();
  const list = useQuery({
    queryKey: [org, "billing", "invoices", pages.cursor],
    queryFn: () =>
      api<Page<Invoice>>("/billing/invoices", { query: { cursor: pages.cursor ?? undefined, limit: 10 } }),
    placeholderData: keepPreviousData,
  });
  if (list.error) return <ErrorState error={list.error} retry={() => void list.refetch()} />;
  if (list.data && !list.data.items.length && !pages.cursor)
    return (
      <EmptyState
        icon={<Receipt className="size-8" />}
        title="No invoices yet"
        description="Invoices appear after the first payment."
      />
    );
  return (
    <>
      <Table>
        <THead>
          <TR>
            <TH>Invoice</TH>
            <TH>Date</TH>
            <TH>Plan</TH>
            <TH>Reason</TH>
            <TH className="text-right">Total</TH>
            <TH>Status</TH>
          </TR>
        </THead>
        <TBody>
          {list.data?.items.map((i) => (
            <TR key={i.id}>
              <TD>
                <Link
                  className="font-medium underline-offset-4 hover:underline"
                  href={`/billing/invoices/${i.id}`}
                >
                  {i.number}
                </Link>
              </TD>
              <TD>{formatDate(i.issued_at)}</TD>
              <TD className="capitalize">
                {i.plan_code} · {i.billing_cycle}
              </TD>
              <TD className="capitalize">{i.reason}</TD>
              <TD className="text-right tabular-nums">{formatPaise(i.total_paise)}</TD>
              <TD>
                <Badge variant={i.status === "paid" ? "success" : "destructive"}>{i.status}</Badge>
              </TD>
            </TR>
          ))}
        </TBody>
      </Table>
      <Pager pages={pages} nextCursor={list.data?.next_cursor} />
    </>
  );
}

export function BillingView() {
  const org = useOrgKey();
  const qc = useQueryClient();
  const { can, role } = useAuth();
  const canManage = can("billing:manage");
  const sub = useSubscription();
  const plans = usePlans();
  const [cycle, setCycle] = useState<BillingCycle>("monthly");
  const [checkout, setCheckout] = useState<Checkout | null>(null);
  const refresh = () => void qc.invalidateQueries({ queryKey: [org, "billing"] });

  const start = useMutation({
    mutationFn: (plan: Plan) =>
      api<Checkout>("/billing/checkout", {
        method: "POST",
        body: { plan_code: plan.code, billing_cycle: cycle },
      }),
    onSuccess: (c) => {
      if (c.fulfilled) {
        toast.success(`${c.plan.name} is active (covered by credit)`);
        refresh();
      } else setCheckout(c);
    },
  });
  const schedule = useMutation({
    mutationFn: (plan: Plan) =>
      api<Subscription>("/billing/subscription/change", {
        method: "POST",
        body: { plan_code: plan.code, billing_cycle: cycle },
      }),
    onSuccess: (s) => {
      toast.success(`Switching to ${s.pending_plan?.name} at the end of the period`);
      refresh();
    },
  });
  const cancel = useMutation({
    mutationFn: () => api<Subscription>("/billing/subscription/cancel", { method: "POST" }),
    onSuccess: () => refresh(),
  });

  if (role && !can("billing:read"))
    return (
      <EmptyState
        title="Billing is managed by the organization owner"
        description="Ask an owner or admin about the plan and invoices."
      />
    );
  if (sub.error || plans.error)
    return <ErrorState error={sub.error ?? plans.error} retry={() => void sub.refetch()} />;
  // The subscription query stays disabled (not "loading") until the session knows the org and role.
  if (!sub.data || !plans.data) return <PageSkeleton />;
  const s = sub.data;
  return (
    <>
      <PageHeader
        title="Plan & billing"
        description={
          canManage ? "Your plan, usage and invoices." : "Only the organization owner can change the plan."
        }
      />
      {s.gateway_mode === "mock" && (
        <div className="mb-6 flex items-start gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
          <FlaskConical className="mt-0.5 size-4 shrink-0 text-amber-600" aria-hidden />
          <p>
            <strong>Test mode.</strong> Payments go through a simulated Razorpay gateway: orders, signatures
            and webhooks follow Razorpay&apos;s flow, but nothing is charged and no request leaves this
            server.
          </p>
        </div>
      )}
      <div className="mb-8 grid gap-4 lg:grid-cols-2">
        <CurrentPlan sub={s} canManage={canManage} refresh={refresh} />
        <Card>
          <CardHeader>
            <CardTitle>Usage this period</CardTitle>
            <CardDescription>
              Since {formatDate(s.current_period_start)}. Limits of the {s.effective_plan.name} plan.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-4">
            <Meter
              label="AI tokens"
              used={s.tokens.used}
              limit={s.tokens.limit ?? null}
              hint={
                s.tokens.included && s.tokens.limit && s.tokens.included < s.tokens.limit
                  ? `${formatLimit(s.tokens.included)} included; usage above that is billed at renewal.`
                  : undefined
              }
            />
            <Meter
              label="Seats (members + pending invites)"
              used={s.seats.used}
              limit={s.seats.limit ?? null}
            />
            <Meter label="Workspaces" used={s.workspaces.used} limit={s.workspaces.limit ?? null} />
          </CardContent>
        </Card>
      </div>

      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold">Plans</h2>
        <div
          role="radiogroup"
          aria-label="Billing cycle"
          className="inline-flex rounded-md border p-0.5 text-sm"
        >
          {(["monthly", "yearly"] as const).map((c) => (
            <button
              key={c}
              role="radio"
              aria-checked={cycle === c}
              onClick={() => setCycle(c)}
              className={cn(
                "rounded px-3 py-1 capitalize",
                cycle === c ? "bg-primary text-primary-foreground" : "hover:bg-accent",
              )}
            >
              {c}
            </button>
          ))}
        </div>
      </div>
      <div className="mb-10 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {plans.data.map((p) => (
          <PlanCard
            key={p.code}
            plan={p}
            cycle={cycle}
            sub={s}
            canManage={canManage}
            busy={start.isPending || schedule.isPending || cancel.isPending}
            onAction={(plan, kind) => {
              if (kind === "checkout") start.mutate(plan);
              else if (kind === "schedule") schedule.mutate(plan);
              else if (kind === "cancel" && window.confirm(`${planAction(plan, cycle, s).label}?`))
                cancel.mutate();
            }}
          />
        ))}
      </div>

      <h2 className="mb-4 text-lg font-semibold">Invoices</h2>
      <Invoices />

      <MockCheckoutDialog
        checkout={checkout}
        onClose={() => setCheckout(null)}
        onPaid={(next) => {
          setCheckout(null);
          toast.success(`Payment received: ${next.plan.name} is active`);
          qc.setQueryData([org, "billing", "subscription"], next);
          refresh();
        }}
      />
    </>
  );
}
