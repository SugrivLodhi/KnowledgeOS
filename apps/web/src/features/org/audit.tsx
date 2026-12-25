"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { EmptyState, ErrorState, PageHeader, Skeleton } from "@/components/ui/feedback";
import { Input, NativeSelect } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { api } from "@/lib/api";
import { useOrgKey } from "@/lib/queries";
import type { AuditLog, Page } from "@/lib/types";
import { formatDate } from "@/lib/utils";

const RESOURCE_TYPES = [
  "agent_run",
  "assistant",
  "conversation",
  "document",
  "evaluation_case",
  "evaluation_dataset",
  "evaluation_run",
  "ingestion_job",
  "invitation",
  "knowledge_base",
  "mcp_server",
  "memory",
  "organization",
  "tool",
  "user",
  "workspace",
];

export function AuditView() {
  const org = useOrgKey();
  const [action, setAction] = useState("");
  const [resourceType, setResourceType] = useState("");
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const cursor = cursors[cursors.length - 1];
  const q = useQuery({
    queryKey: [org, "audit", action, resourceType, cursor],
    queryFn: () =>
      api<Page<AuditLog>>("/audit-logs", {
        query: { action, resource_type: resourceType, cursor, limit: 50 },
      }),
    placeholderData: keepPreviousData,
  });
  const reset = () => setCursors([null]);
  return (
    <>
      <PageHeader title="Audit log" description="Append-only record of every change in this organization." />
      <div className="mb-3 flex flex-wrap gap-2">
        <Input
          placeholder="Action prefix, e.g. document. or quota.update"
          value={action}
          onChange={(e) => {
            setAction(e.target.value);
            reset();
          }}
          className="max-w-xs"
          aria-label="Filter by action"
        />
        <NativeSelect
          value={resourceType}
          onChange={(e) => {
            setResourceType(e.target.value);
            reset();
          }}
          className="w-48"
          aria-label="Filter by resource type"
        >
          <option value="">All resources</option>
          {RESOURCE_TYPES.map((r) => (
            <option key={r} value={r}>
              {r.replaceAll("_", " ")}
            </option>
          ))}
        </NativeSelect>
      </div>
      {q.isError && <ErrorState error={q.error} />}
      {q.isLoading && <Skeleton className="h-64" />}
      {q.data?.items.length === 0 && <EmptyState title="No matching audit entries" />}
      {!!q.data?.items.length && (
        <Table>
          <THead>
            <tr>
              <TH>When</TH>
              <TH>Actor</TH>
              <TH>Action</TH>
              <TH>Resource</TH>
              <TH>Details</TH>
            </tr>
          </THead>
          <TBody>
            {q.data.items.map((e) => (
              <TR key={e.id}>
                <TD className="whitespace-nowrap text-muted-foreground">{formatDate(e.created_at)}</TD>
                <TD>{e.actor_email ?? <span className="text-muted-foreground">system</span>}</TD>
                <TD className="font-mono text-xs">{e.action}</TD>
                <TD className="text-xs">
                  {e.resource_type}
                  {e.resource_id && (
                    <span className="block font-mono text-muted-foreground">
                      {e.resource_id.slice(0, 8)}…
                    </span>
                  )}
                </TD>
                <TD className="max-w-md">
                  {Object.keys(e.details).length > 0 && (
                    <code className="line-clamp-2 break-all text-xs text-muted-foreground">
                      {JSON.stringify(e.details)}
                    </code>
                  )}
                </TD>
              </TR>
            ))}
          </TBody>
        </Table>
      )}
      <div className="mt-3 flex justify-end gap-2">
        <Button
          variant="outline"
          size="sm"
          disabled={cursors.length <= 1}
          onClick={() => setCursors((c) => c.slice(0, -1))}
        >
          Newer
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={!q.data?.next_cursor}
          onClick={() => setCursors((c) => [...c, q.data!.next_cursor!])}
        >
          Older
        </Button>
      </div>
    </>
  );
}
