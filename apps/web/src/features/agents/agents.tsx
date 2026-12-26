"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Ban, Check, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Pager, useCursorPages } from "@/components/ui/pager";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  EmptyState,
  ErrorState,
  PageHeader,
  PageSkeleton,
  Skeleton,
  StatCard,
} from "@/components/ui/feedback";
import { Input, NativeSelect } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { useAgentRun, useAgentRuns, useAssistants, useOrgKey } from "@/lib/queries";
import type { Approval, Step } from "@/lib/types";
import { formatDate, formatRelative } from "@/lib/utils";

function duration(start: string | null, end: string | null): string {
  if (!start) return "—";
  const ms = new Date(end ?? Date.now()).getTime() - new Date(start).getTime();
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function AgentRunsView() {
  const [status, setStatus] = useState("");
  const pages = useCursorPages();
  const runs = useAgentRuns(status || undefined, pages.cursor);
  const assistants = useAssistants();
  const names = new Map(assistants.data?.map((a) => [a.id, a.name]));
  return (
    <>
      <PageHeader
        title="Agent runs"
        description="Every agent execution with its tool calls, approvals, guardrail results and usage."
        actions={
          <NativeSelect
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              pages.reset();
            }}
            className="w-48"
            aria-label="Filter by status"
          >
            <option value="">All statuses</option>
            <option value="awaiting_approval">Awaiting approval</option>
            <option value="running">Running</option>
            <option value="completed">Completed</option>
            <option value="failed">Failed</option>
            <option value="cancelled">Cancelled</option>
          </NativeSelect>
        }
      />
      {runs.isError && <ErrorState error={runs.error} />}
      {runs.isLoading && <Skeleton className="h-48" />}
      {runs.data?.items.length === 0 && (
        <EmptyState title="No agent runs" description="Chat with an agent-mode assistant to start a run." />
      )}
      {!!runs.data?.items.length && (
        <Table>
          <THead>
            <tr>
              <TH>Input</TH>
              <TH>Assistant</TH>
              <TH>Status</TH>
              <TH>Turns</TH>
              <TH>Duration</TH>
              <TH>Started</TH>
            </tr>
          </THead>
          <TBody>
            {runs.data.items.map((r) => (
              <TR key={r.id}>
                <TD className="max-w-md">
                  <Link
                    href={`/agents/runs/${r.id}`}
                    className="line-clamp-2 font-medium text-primary hover:underline"
                  >
                    {r.input}
                  </Link>
                </TD>
                <TD>{names.get(r.assistant_id) ?? "—"}</TD>
                <TD>
                  <StatusBadge status={r.status} />
                </TD>
                <TD>{r.turns}</TD>
                <TD>{duration(r.started_at, r.finished_at)}</TD>
                <TD className="whitespace-nowrap text-muted-foreground">{formatRelative(r.created_at)}</TD>
              </TR>
            ))}
          </TBody>
        </Table>
      )}
      <Pager pages={pages} nextCursor={runs.data?.next_cursor} className="mt-3 flex justify-end gap-2" />
    </>
  );
}

function StepRow({ step }: { step: Step }) {
  const [open, setOpen] = useState(false);
  const hasDetail = step.input != null || step.output != null;
  return (
    <li className="relative border-l pb-4 pl-5 last:pb-0">
      <span className="absolute -left-1.5 top-1 size-3 rounded-full border-2 border-background bg-primary" />
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge variant="outline">{step.type.replaceAll("_", " ")}</Badge>
        {step.name && <span className="font-mono text-xs">{step.name}</span>}
        <StatusBadge status={step.status} />
        {step.latency_ms != null && (
          <span className="text-xs text-muted-foreground">{step.latency_ms} ms</span>
        )}
        {hasDetail && (
          <button
            className="text-xs text-primary hover:underline"
            onClick={() => setOpen((o) => !o)}
            aria-expanded={open}
          >
            {open ? "Hide" : "Details"}
          </button>
        )}
      </div>
      {open && (
        <div className="mt-2 grid gap-2 text-xs">
          {step.input != null && (
            <pre className="overflow-x-auto whitespace-pre-wrap rounded-md bg-muted p-2">
              {typeof step.input === "string" ? step.input : JSON.stringify(step.input, null, 2)}
            </pre>
          )}
          {step.output != null && (
            <pre className="max-h-72 overflow-auto whitespace-pre-wrap rounded-md bg-muted p-2">
              {typeof step.output === "string" ? step.output : JSON.stringify(step.output, null, 2)}
            </pre>
          )}
        </div>
      )}
    </li>
  );
}

function ApprovalRow({ runId, approval }: { runId: string; approval: Approval }) {
  const org = useOrgKey();
  const qc = useQueryClient();
  const [reason, setReason] = useState("");
  const decide = useMutation({
    mutationFn: (approve: boolean) =>
      api(`/agent-runs/${runId}/approvals/${approval.id}`, {
        method: "POST",
        body: { approve, reason: reason || undefined },
      }),
    onSuccess: () => {
      toast.success("Decision recorded");
      void qc.invalidateQueries({ queryKey: [org, "agent-run", runId] });
    },
  });
  return (
    <div className="grid gap-2 rounded-md border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-mono text-sm font-medium">{approval.tool_name}</span>
        <StatusBadge status={approval.status} />
      </div>
      <pre className="overflow-x-auto whitespace-pre-wrap rounded bg-muted p-2 text-xs">
        {JSON.stringify(approval.arguments, null, 2)}
      </pre>
      {approval.status === "pending" ? (
        <div className="flex flex-wrap gap-2">
          <Input
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Reason (optional)"
            className="max-w-xs"
            aria-label="Reason"
          />
          <Button
            size="sm"
            onClick={() => decide.mutate(true)}
            loading={decide.isPending && decide.variables === true}
          >
            <Check /> Approve
          </Button>
          <Button
            size="sm"
            variant="outline"
            onClick={() => decide.mutate(false)}
            loading={decide.isPending && decide.variables === false}
          >
            <X /> Reject
          </Button>
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">
          {approval.status} {formatDate(approval.decided_at)} {approval.reason ? `— ${approval.reason}` : ""}
        </p>
      )}
    </div>
  );
}

export function AgentRunView({ id }: { id: string }) {
  const run = useAgentRun(id);
  const org = useOrgKey();
  const qc = useQueryClient();
  const cancel = useMutation({
    mutationFn: () => api(`/agent-runs/${id}/cancel`, { method: "POST" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: [org, "agent-run", id] }),
  });
  if (run.isError) return <ErrorState error={run.error} />;
  if (!run.data) return <PageSkeleton />;
  const r = run.data;
  const usage = r.usage as { input_tokens?: number; output_tokens?: number; requests?: number };
  const active = ["queued", "running", "awaiting_approval"].includes(r.status);
  return (
    <>
      <PageHeader
        title="Agent run"
        description={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={r.status} /> started {formatDate(r.started_at ?? r.created_at)}
            {r.conversation_id && (
              <Link href={`/chat/${r.conversation_id}`} className="text-primary hover:underline">
                Open conversation
              </Link>
            )}
          </span>
        }
        actions={
          active && (
            <Button variant="outline" onClick={() => cancel.mutate()} loading={cancel.isPending}>
              <Ban /> Cancel run
            </Button>
          )
        }
      />
      <div className="mb-6 grid gap-3 sm:grid-cols-4">
        <StatCard label="Turns" value={r.turns} />
        <StatCard label="Duration" value={duration(r.started_at, r.finished_at)} />
        <StatCard label="Input tokens" value={usage.input_tokens ?? 0} />
        <StatCard label="Output tokens" value={usage.output_tokens ?? 0} />
      </div>
      <div className="grid gap-4 lg:grid-cols-[1fr_1.2fr]">
        <div className="grid content-start gap-4">
          <Card>
            <CardHeader>
              <CardTitle>Input</CardTitle>
            </CardHeader>
            <CardContent className="whitespace-pre-wrap text-sm">{r.input}</CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Output</CardTitle>
            </CardHeader>
            <CardContent className="whitespace-pre-wrap text-sm">
              {r.output ?? (
                <span className="text-muted-foreground">{active ? "Still running…" : "No output"}</span>
              )}
              {r.error && <p className="mt-2 text-xs text-destructive">error: {r.error}</p>}
            </CardContent>
          </Card>
          {r.approvals.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>Approvals</CardTitle>
              </CardHeader>
              <CardContent className="grid gap-2">
                {r.approvals.map((a) => (
                  <ApprovalRow key={a.id} runId={r.id} approval={a} />
                ))}
              </CardContent>
            </Card>
          )}
        </div>
        <Card>
          <CardHeader>
            <CardTitle>Execution trace</CardTitle>
          </CardHeader>
          <CardContent>
            {r.steps.length === 0 ? (
              <p className="text-sm text-muted-foreground">No steps recorded yet.</p>
            ) : (
              <ol className="ml-1.5">
                {r.steps.map((s) => (
                  <StepRow key={s.id} step={s} />
                ))}
              </ol>
            )}
          </CardContent>
        </Card>
      </div>
    </>
  );
}
