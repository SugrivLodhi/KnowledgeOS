"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, PageHeader, PageSkeleton, StatCard } from "@/components/ui/feedback";
import { NativeSelect } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api, ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { PlatformOrg, PlatformOverview } from "@/lib/types";
import { formatDate, formatNumber } from "@/lib/utils";
import { formatPaise } from "./money";

const STATUS_VARIANT: Record<string, "success" | "warning" | "destructive" | "secondary"> = {
  active: "success",
  trialing: "secondary",
  past_due: "destructive",
  free: "secondary",
};

function OrgActions({ org, done }: { org: PlatformOrg; done: () => void }) {
  const act = useMutation({
    mutationFn: async (a: string) => {
      if (a.startsWith("assign:")) {
        await api(`/billing/platform/orgs/${org.org_id}/assign-plan`, {
          method: "POST",
          body: { plan_code: a.slice(7), months: 12 },
        });
        return `Assigned ${a.slice(7)} for 12 months`;
      }
      if (a === "extend") {
        await api(`/billing/platform/orgs/${org.org_id}/extend-trial`, { method: "POST", body: { days: 7 } });
        return "Trial extended by 7 days";
      }
      const r = await api<{ outcome: string }>(`/billing/platform/orgs/${org.org_id}/simulate`, {
        method: "POST",
        body: { action: a },
      });
      return `Simulated: ${r.outcome.replaceAll("_", " ")}`;
    },
    onSuccess: (msg) => {
      toast.success(msg);
      done();
    },
  });
  return (
    <NativeSelect
      aria-label={`Actions for ${org.name}`}
      value=""
      disabled={act.isPending}
      onChange={(e) => e.target.value && act.mutate(e.target.value)}
      className="h-8 w-44 text-xs"
    >
      <option value="">Actions…</option>
      <optgroup label="Simulate (test mode)">
        <option value="renew">Period ends now (renew)</option>
        <option value="fail">Period ends, card declined</option>
        {org.status === "past_due" && <option value="end_grace">End grace period</option>}
      </optgroup>
      <optgroup label="Support">
        {org.status === "trialing" && <option value="extend">Extend trial 7 days</option>}
        <option value="assign:enterprise">Assign Enterprise (12 mo)</option>
        <option value="assign:business">Comp Business (12 mo)</option>
        <option value="assign:free">Move to Free</option>
      </optgroup>
    </NativeSelect>
  );
}

export function PlatformView() {
  const { me } = useAuth();
  const qc = useQueryClient();
  const enabled = !!me?.user.is_platform_admin;
  const overview = useQuery({
    queryKey: ["platform", "overview"],
    queryFn: () => api<PlatformOverview>("/billing/platform/overview"),
    enabled,
  });
  const orgs = useQuery({
    queryKey: ["platform", "orgs"],
    queryFn: () => api<PlatformOrg[]>("/billing/platform/orgs"),
    enabled,
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["platform"] });
  if (!enabled || (overview.error instanceof ApiError && overview.error.status === 404))
    return (
      <EmptyState
        title="Not available"
        description="The platform console is for the operator of this KnowledgeOS installation (granted with python -m app.cli grant-platform-admin)."
      />
    );
  if (overview.error || orgs.error) return <ErrorState error={overview.error ?? orgs.error} />;
  if (!overview.data || !orgs.data) return <PageSkeleton />;
  const o = overview.data;
  return (
    <>
      <PageHeader
        title="Platform console"
        description="Revenue and subscriptions across every customer organization. Amounts exclude GST."
      />
      <div className="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="MRR" value={formatPaise(o.mrr_paise)} hint="Active + past-due paid plans" />
        <StatCard label="ARR" value={formatPaise(o.arr_paise)} />
        <StatCard label="Revenue (30 days)" value={formatPaise(o.revenue_30d_paise)} hint="Paid invoices" />
        <StatCard label="Failed payments (30 days)" value={formatNumber(o.failed_payments_30d)} />
      </div>
      <div className="mb-6 grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Organizations by status</CardTitle>
            <CardDescription>{formatNumber(o.organizations)} organizations</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-2">
            {Object.entries(o.by_status).map(([k, v]) => (
              <Badge key={k} variant={STATUS_VARIANT[k] ?? "outline"}>
                {k.replaceAll("_", " ")}: {v}
              </Badge>
            ))}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Organizations by plan</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-2">
            {Object.entries(o.by_plan).map(([k, v]) => (
              <Badge key={k} variant="outline" className="capitalize">
                {k}: {v}
              </Badge>
            ))}
          </CardContent>
        </Card>
      </div>
      <Table>
        <THead>
          <TR>
            <TH>Organization</TH>
            <TH>Plan</TH>
            <TH>Status</TH>
            <TH>Period end</TH>
            <TH className="text-right">Seats</TH>
            <TH className="text-right">MRR</TH>
            <TH>Last invoice</TH>
            <TH>
              <span className="sr-only">Actions</span>
            </TH>
          </TR>
        </THead>
        <TBody>
          {orgs.data.map((org) => (
            <TR key={org.org_id}>
              <TD>
                <p className="font-medium">{org.name}</p>
                <p className="text-xs text-muted-foreground">since {formatDate(org.created_at)}</p>
              </TD>
              <TD className="capitalize">
                {org.plan_code} · {org.billing_cycle}
              </TD>
              <TD>
                <Badge variant={STATUS_VARIANT[org.status] ?? "outline"}>
                  {org.status.replaceAll("_", " ")}
                </Badge>
              </TD>
              <TD>{formatDate(org.trial_ends_at ?? org.current_period_end)}</TD>
              <TD className="text-right tabular-nums">{org.seats_used}</TD>
              <TD className="text-right tabular-nums">{formatPaise(org.mrr_paise)}</TD>
              <TD className="text-xs">
                {org.last_invoice
                  ? `${String(org.last_invoice.number)} · ${String(org.last_invoice.status)}`
                  : "—"}
              </TD>
              <TD>
                <OrgActions org={org} done={refresh} />
              </TD>
            </TR>
          ))}
        </TBody>
      </Table>
    </>
  );
}
