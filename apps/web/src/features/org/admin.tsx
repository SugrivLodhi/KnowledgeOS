"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState, PageHeader, Skeleton, StatCard } from "@/components/ui/feedback";
import { Field, Input, NativeSelect } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useOrgKey } from "@/lib/queries";
import type { Overview, Quota, UsageSummary, UserActivity } from "@/lib/types";
import { formatBytes, formatNumber, formatRelative, formatUsd } from "@/lib/utils";

type Bucket = {
  key: string;
  name?: string;
  email?: string;
  requests: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  avg_latency_ms: number;
  errors: number;
};

const RANGES = [
  { days: 7, label: "Last 7 days" },
  { days: 30, label: "Last 30 days" },
  { days: 90, label: "Last 90 days" },
];

const dayKey = (d: Date) => d.toISOString().slice(0, 10);
const shortDay = (iso: string) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });

/** Fill missing days with zeros so the time axis is continuous. */
export function fillDays(
  rows: { day: string; tokens: number; requests: number; cost_usd: number }[],
  days: number,
  end = new Date(),
) {
  const byDay = new Map(rows.map((r) => [r.day, r]));
  const out = [];
  for (let i = days - 1; i >= 0; i--) {
    const d = new Date(Date.UTC(end.getUTCFullYear(), end.getUTCMonth(), end.getUTCDate() - i));
    const k = dayKey(d);
    out.push(byDay.get(k) ?? { day: k, tokens: 0, requests: 0, cost_usd: 0 });
  }
  return out;
}

function DayTooltip({ active, payload }: { active?: boolean; payload?: readonly { payload?: unknown }[] }) {
  if (!active || !payload?.length) return null;
  const row = payload[0].payload as { day: string; tokens: number; requests: number; cost_usd: number };
  return (
    <div className="rounded-md border bg-card px-3 py-2 text-xs shadow-md">
      <p className="font-medium">{shortDay(row.day)}</p>
      <p className="mt-1 flex items-center gap-1.5">
        <span className="inline-block size-2 rounded-sm bg-series-1" aria-hidden />
        <span className="tabular-nums">{formatNumber(row.tokens)}</span> tokens
      </p>
      <p className="text-muted-foreground tabular-nums">
        {formatNumber(row.requests)} requests · {formatUsd(row.cost_usd)}
      </p>
    </div>
  );
}

function DailyChart({ data }: { data: ReturnType<typeof fillDays> }) {
  const [asTable, setAsTable] = useState(false);
  const total = data.reduce((s, d) => s + d.tokens, 0);
  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-2">
        <div>
          <CardTitle>Tokens per day</CardTitle>
          <CardDescription>
            Input + output tokens across all model and embedding calls (UTC days).
          </CardDescription>
        </div>
        <Button size="sm" variant="ghost" onClick={() => setAsTable((v) => !v)} aria-pressed={asTable}>
          {asTable ? "Show chart" : "Show table"}
        </Button>
      </CardHeader>
      <CardContent>
        {asTable ? (
          <div className="max-h-72 overflow-auto">
            <Table>
              <THead>
                <tr>
                  <TH>Day</TH>
                  <TH className="text-right">Tokens</TH>
                  <TH className="text-right">Requests</TH>
                  <TH className="text-right">Cost</TH>
                </tr>
              </THead>
              <TBody>
                {data.map((d) => (
                  <TR key={d.day}>
                    <TD>{shortDay(d.day)}</TD>
                    <TD className="text-right tabular-nums">{formatNumber(d.tokens)}</TD>
                    <TD className="text-right tabular-nums">{formatNumber(d.requests)}</TD>
                    <TD className="text-right tabular-nums">{formatUsd(d.cost_usd)}</TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </div>
        ) : total === 0 ? (
          <p className="py-16 text-center text-sm text-muted-foreground">No usage recorded in this period.</p>
        ) : (
          <div
            className="h-64"
            role="img"
            aria-label={`Bar chart of tokens per day, ${formatNumber(total)} total`}
          >
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }} barCategoryGap={2}>
                <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
                <XAxis
                  dataKey="day"
                  tickFormatter={shortDay}
                  tickLine={false}
                  axisLine={{ stroke: "var(--border)" }}
                  tick={{ fill: "var(--muted-foreground)", fontSize: 11 }}
                  minTickGap={24}
                />
                <YAxis
                  tickFormatter={(v: number) => formatNumber(v)}
                  tickLine={false}
                  axisLine={false}
                  width={52}
                  tick={{ fill: "var(--muted-foreground)", fontSize: 11 }}
                />
                <Tooltip
                  content={(p) => <DayTooltip active={p.active} payload={p.payload} />}
                  cursor={{ fill: "var(--muted)", stroke: "none" }}
                />
                <Bar
                  dataKey="tokens"
                  fill="var(--series-1)"
                  radius={[4, 4, 0, 0]}
                  maxBarSize={28}
                  isAnimationActive={false}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

/** Ranked breakdown: one hue, bar length = tokens, numbers as text (doubles as the table view). */
function Breakdown({ title, rows, label }: { title: string; rows: Bucket[]; label: (b: Bucket) => string }) {
  const max = Math.max(1, ...rows.map((r) => r.input_tokens + r.output_tokens));
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{title}</CardTitle>
      </CardHeader>
      <CardContent>
        {rows.length === 0 ? (
          <p className="text-sm text-muted-foreground">No data.</p>
        ) : (
          <Table>
            <THead>
              <tr>
                <TH>Name</TH>
                <TH className="w-2/5">Tokens</TH>
                <TH className="text-right">Requests</TH>
                <TH className="text-right">Cost</TH>
              </tr>
            </THead>
            <TBody>
              {rows.slice(0, 8).map((r) => {
                const t = r.input_tokens + r.output_tokens;
                return (
                  <TR key={r.key}>
                    <TD className="max-w-40 truncate" title={label(r)}>
                      {label(r)}
                      {r.errors > 0 && (
                        <span className="ml-1 text-xs text-destructive">({r.errors} errors)</span>
                      )}
                    </TD>
                    <TD>
                      <div className="flex items-center gap-2">
                        <div className="h-2 flex-1 rounded-sm bg-muted">
                          <div
                            className="h-2 rounded-sm bg-series-1"
                            style={{ width: `${(t / max) * 100}%` }}
                          />
                        </div>
                        <span className="w-14 text-right text-xs tabular-nums">{formatNumber(t)}</span>
                      </div>
                    </TD>
                    <TD className="text-right tabular-nums">{formatNumber(r.requests)}</TD>
                    <TD className="text-right tabular-nums">{formatUsd(r.cost_usd)}</TD>
                  </TR>
                );
              })}
            </TBody>
          </Table>
        )}
        {rows.length > 8 && (
          <p className="mt-2 text-xs text-muted-foreground">Showing top 8 of {rows.length}.</p>
        )}
      </CardContent>
    </Card>
  );
}

function Meter({ used, limit, label }: { used: number; limit: number | null; label: string }) {
  const pct = limit ? Math.min(100, (used / limit) * 100) : 0;
  const over = limit !== null && pct >= 90;
  return (
    <div>
      <div className="flex justify-between text-sm">
        <span>{label}</span>
        <span className="tabular-nums text-muted-foreground">
          {limit ? `${pct.toFixed(1)}%` : "no limit"}
        </span>
      </div>
      <div
        className="mt-1 h-2 rounded-sm bg-muted"
        role="meter"
        aria-label={label}
        aria-valuenow={Math.round(pct)}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <div
          className={over ? "h-2 rounded-sm bg-destructive" : "h-2 rounded-sm bg-series-1"}
          style={{ width: `${pct}%` }}
        />
      </div>
      {over && (
        <p className="mt-1 flex items-center gap-1 text-xs text-destructive">
          <AlertTriangle className="size-3" /> Near limit — requests will be rejected with 429 once exceeded.
        </p>
      )}
    </div>
  );
}

function QuotaCard() {
  const org = useOrgKey();
  const qc = useQueryClient();
  const { can } = useAuth();
  const q = useQuery({ queryKey: [org, "quota"], queryFn: () => api<Quota>("/usage/quota") });
  const [edit, setEdit] = useState<{ tokens: string; rpm: string; storage: string } | null>(null);
  const save = useMutation({
    mutationFn: (e: { tokens: string; rpm: string; storage: string }) =>
      api<Quota>("/usage/quota", {
        method: "PATCH",
        body: {
          monthly_token_limit: Number(e.tokens),
          requests_per_minute: Number(e.rpm),
          max_storage_mb: e.storage ? Number(e.storage) : null,
          clear_storage_limit: !e.storage,
        },
      }),
    onSuccess: (data) => {
      qc.setQueryData([org, "quota"], data);
      setEdit(null);
      toast.success("Quotas updated");
    },
  });
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data) return <Skeleton className="h-40" />;
  const d = q.data;
  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-2">
        <div>
          <CardTitle>Quotas</CardTitle>
          <CardDescription>
            {formatNumber(d.monthly_token_limit)} tokens / month · {d.requests_per_minute} requests / minute
          </CardDescription>
        </div>
        {can("quotas:manage") && !edit && (
          <Button
            size="sm"
            variant="outline"
            onClick={() =>
              setEdit({
                tokens: String(d.monthly_token_limit),
                rpm: String(d.requests_per_minute),
                storage: d.max_storage_mb ? String(d.max_storage_mb) : "",
              })
            }
          >
            Edit
          </Button>
        )}
      </CardHeader>
      <CardContent className="grid gap-4">
        <Meter
          label={`Tokens this month: ${formatNumber(d.tokens_used_this_month)}`}
          used={d.tokens_used_this_month}
          limit={d.monthly_token_limit || null}
        />
        <Meter
          label={`Storage: ${formatBytes(d.storage_used_bytes)}${d.max_storage_mb ? ` of ${formatNumber(d.max_storage_mb)} MB` : ""}`}
          used={d.storage_used_bytes}
          limit={d.max_storage_mb ? d.max_storage_mb * 1024 * 1024 : null}
        />
        {edit && (
          <form
            className="grid gap-3 border-t pt-4 sm:grid-cols-3"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate(edit);
            }}
          >
            <Field label="Monthly tokens" htmlFor="q-tokens">
              <Input
                id="q-tokens"
                type="number"
                min={0}
                value={edit.tokens}
                onChange={(e) => setEdit({ ...edit, tokens: e.target.value })}
                required
              />
            </Field>
            <Field label="Requests / minute" htmlFor="q-rpm">
              <Input
                id="q-rpm"
                type="number"
                min={1}
                value={edit.rpm}
                onChange={(e) => setEdit({ ...edit, rpm: e.target.value })}
                required
              />
            </Field>
            <Field label="Storage MB (blank = none)" htmlFor="q-storage">
              <Input
                id="q-storage"
                type="number"
                min={1}
                value={edit.storage}
                onChange={(e) => setEdit({ ...edit, storage: e.target.value })}
              />
            </Field>
            <div className="flex gap-2 sm:col-span-3">
              <Button type="submit" loading={save.isPending}>
                Save quotas
              </Button>
              <Button type="button" variant="ghost" onClick={() => setEdit(null)}>
                Cancel
              </Button>
            </div>
          </form>
        )}
      </CardContent>
    </Card>
  );
}

function OverviewTiles() {
  const org = useOrgKey();
  const q = useQuery({ queryKey: [org, "overview"], queryFn: () => api<Overview>("/admin/overview") });
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data) return <Skeleton className="h-24" />;
  const o = q.data;
  const ms = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v)} ms`);
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <StatCard
        label="Documents"
        value={formatNumber(o.documents)}
        hint={`${formatNumber(o.chunks)} chunks · ${o.knowledge_bases} knowledge bases`}
      />
      <StatCard
        label="Messages (30d)"
        value={formatNumber(o.messages_last_30d)}
        hint={`${o.conversations} conversations · ${o.assistants} assistants`}
      />
      <StatCard
        label="Retrieval latency"
        value={ms(o.retrieval_latency_p95_ms)}
        hint={`p95 · p50 ${ms(o.retrieval_latency_p50_ms)} · ${formatNumber(o.retrievals_last_30d)} searches, ${o.zero_result_retrievals_last_30d} empty`}
      />
      <StatCard
        label="Needs attention"
        value={formatNumber(o.pending_approvals + o.failed_ingestion_jobs)}
        hint={`${o.pending_approvals} pending approvals · ${o.failed_ingestion_jobs} failed ingestions`}
      />
    </div>
  );
}

function ActivityTable({ days }: { days: number }) {
  const org = useOrgKey();
  const { can } = useAuth();
  const q = useQuery({
    queryKey: [org, "activity", days],
    queryFn: () => api<UserActivity[]>("/admin/activity", { query: { days } }),
    enabled: can("members:manage"),
  });
  if (!can("members:manage")) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>User activity</CardTitle>
      </CardHeader>
      <CardContent>
        {q.isError && <ErrorState error={q.error} />}
        {q.isLoading && <Skeleton className="h-32" />}
        {q.data && (
          <Table>
            <THead>
              <tr>
                <TH>User</TH>
                <TH>Role</TH>
                <TH>Last active</TH>
                <TH className="text-right">Messages</TH>
                <TH className="text-right">Agent runs</TH>
                <TH className="text-right">Tokens</TH>
                <TH className="text-right">Cost</TH>
              </tr>
            </THead>
            <TBody>
              {q.data.map((u) => (
                <TR key={u.user_id}>
                  <TD>
                    <p className="font-medium">{u.full_name || u.email}</p>
                    {u.full_name && <p className="text-xs text-muted-foreground">{u.email}</p>}
                  </TD>
                  <TD className="capitalize">{u.role}</TD>
                  <TD className="text-muted-foreground">
                    {formatRelative(u.last_active_at ?? u.last_login_at)}
                  </TD>
                  <TD className="text-right tabular-nums">{formatNumber(u.messages)}</TD>
                  <TD className="text-right tabular-nums">{formatNumber(u.agent_runs)}</TD>
                  <TD className="text-right tabular-nums">{formatNumber(u.tokens)}</TD>
                  <TD className="text-right tabular-nums">{formatUsd(u.cost_usd)}</TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}

export function AdminView() {
  const org = useOrgKey();
  const [days, setDays] = useState(30);
  const usage = useQuery({
    queryKey: [org, "usage", days],
    queryFn: () => {
      const end = new Date();
      const start = new Date(
        Date.UTC(end.getUTCFullYear(), end.getUTCMonth(), end.getUTCDate() - (days - 1)),
      );
      return api<UsageSummary>("/usage/summary", {
        query: { start: start.toISOString(), end: end.toISOString() },
      });
    },
  });
  const daily = useMemo(
    () =>
      fillDays(
        (usage.data?.by_day ?? []).map((d) => ({ ...d, day: String(d.day) })),
        days,
      ),
    [usage.data, days],
  );
  const t = usage.data?.totals;
  return (
    <>
      <PageHeader
        title="Usage & activity"
        description="Metered model usage, quotas and workspace health for this organization."
        actions={
          <NativeSelect
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            aria-label="Date range"
            className="w-40"
          >
            {RANGES.map((r) => (
              <option key={r.days} value={r.days}>
                {r.label}
              </option>
            ))}
          </NativeSelect>
        }
      />
      <div className="grid gap-4">
        <OverviewTiles />
        {usage.isError && <ErrorState error={usage.error} />}
        {t ? (
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard
              label="Tokens"
              value={formatNumber(t.input_tokens + t.output_tokens)}
              hint={`${formatNumber(t.input_tokens)} in · ${formatNumber(t.output_tokens)} out`}
            />
            <StatCard
              label="Estimated cost"
              value={formatUsd(t.cost_usd)}
              hint="From the configured pricing table"
            />
            <StatCard
              label="Requests"
              value={formatNumber(t.requests)}
              hint={t.errors ? `${t.errors} failed` : "No failures"}
            />
            <StatCard label="Avg model latency" value={`${Math.round(t.avg_latency_ms)} ms`} />
          </div>
        ) : (
          usage.isLoading && <Skeleton className="h-24" />
        )}
        {usage.data && <DailyChart data={daily} />}
        {usage.data && (
          <div className="grid gap-4 lg:grid-cols-2">
            <Breakdown
              title="By operation"
              rows={usage.data.by_operation as Bucket[]}
              label={(b) => b.key.replaceAll("_", " ")}
            />
            <Breakdown title="By model" rows={usage.data.by_model as Bucket[]} label={(b) => b.key} />
            <Breakdown
              title="By assistant"
              rows={usage.data.by_assistant as Bucket[]}
              label={(b) => b.name ?? b.key}
            />
            <Breakdown
              title="By user"
              rows={usage.data.by_user as Bucket[]}
              label={(b) => b.email ?? b.key}
            />
          </div>
        )}
        <QuotaCard />
        <ActivityTable days={days} />
      </div>
    </>
  );
}
