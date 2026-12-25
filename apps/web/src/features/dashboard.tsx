"use client";

import { useQuery } from "@tanstack/react-query";
import { BookOpen, MessagesSquare, Sparkles } from "lucide-react";
import Link from "next/link";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, PageHeader, Skeleton, StatCard } from "@/components/ui/feedback";
import { api } from "@/lib/api";
import { useAuth, useCurrentWorkspace } from "@/lib/auth";
import { useAssistants, useConversations, useKnowledgeBases, useOrgKey } from "@/lib/queries";
import type { Overview } from "@/lib/types";
import { formatNumber, formatRelative } from "@/lib/utils";

function OrgOverview() {
  const org = useOrgKey();
  const q = useQuery({ queryKey: [org, "overview"], queryFn: () => api<Overview>("/admin/overview") });
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const o = q.data;
  if (!o)
    return (
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {Array.from({ length: 8 }, (_, i) => (
          <Skeleton key={i} className="h-24" />
        ))}
      </div>
    );
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <StatCard
        label="Documents"
        value={formatNumber(o.documents)}
        hint={`${formatNumber(o.chunks)} chunks indexed`}
      />
      <StatCard label="Knowledge bases" value={o.knowledge_bases} hint={`${o.workspaces} workspaces`} />
      <StatCard label="Assistants" value={o.assistants} hint={`${o.conversations} conversations`} />
      <StatCard label="Messages (30d)" value={formatNumber(o.messages_last_30d)} />
      <StatCard
        label="Retrieval p95"
        value={o.retrieval_latency_p95_ms != null ? `${Math.round(o.retrieval_latency_p95_ms)} ms` : "—"}
        hint={`${formatNumber(o.retrievals_last_30d)} searches, ${o.zero_result_retrievals_last_30d} with no results`}
      />
      <StatCard label="Pending approvals" value={o.pending_approvals} />
      <StatCard label="Failed ingestion jobs" value={o.failed_ingestion_jobs} />
      <StatCard
        label="Agent runs"
        value={Object.values(o.agent_runs_by_status as Record<string, number>).reduce((a, b) => a + b, 0)}
        hint={Object.entries(o.agent_runs_by_status as Record<string, number>)
          .map(([k, v]) => `${v} ${k.replaceAll("_", " ")}`)
          .join(" · ")}
      />
    </div>
  );
}

export function DashboardView() {
  const { me, can } = useAuth();
  const { workspace } = useCurrentWorkspace();
  const kbs = useKnowledgeBases();
  const assistants = useAssistants();
  const conversations = useConversations();

  return (
    <>
      <PageHeader
        title={`Welcome${me?.user.full_name ? `, ${me.user.full_name.split(" ")[0]}` : ""}`}
        description={workspace ? `Working in ${workspace.name}` : undefined}
        actions={
          <Link href="/chat" className={buttonVariants()}>
            <MessagesSquare /> New chat
          </Link>
        }
      />
      {can("usage:read") && (
        <section className="mb-8" aria-labelledby="overview-heading">
          <h2 id="overview-heading" className="sr-only">
            Organization overview
          </h2>
          <OrgOverview />
        </section>
      )}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle className="flex items-center gap-2">
              <BookOpen className="size-4" /> Knowledge bases
            </CardTitle>
            <Link href="/knowledge" className="text-sm text-primary hover:underline">
              View all
            </Link>
          </CardHeader>
          <CardContent className="grid gap-2">
            {kbs.isLoading && <Skeleton className="h-16" />}
            {kbs.data?.length === 0 && (
              <EmptyState
                title="No knowledge bases yet"
                action={
                  <Link href="/knowledge" className={buttonVariants({ size: "sm" })}>
                    Create one
                  </Link>
                }
              />
            )}
            {kbs.data?.slice(0, 5).map((kb) => (
              <Link
                key={kb.id}
                href={`/knowledge/${kb.id}`}
                className="rounded-md border p-3 hover:bg-accent/50"
              >
                <p className="font-medium">{kb.name}</p>
                <p className="text-xs text-muted-foreground">{kb.document_count ?? 0} documents</p>
              </Link>
            ))}
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle className="flex items-center gap-2">
              <Sparkles className="size-4" /> Assistants
            </CardTitle>
            <Link href="/assistants" className="text-sm text-primary hover:underline">
              View all
            </Link>
          </CardHeader>
          <CardContent className="grid gap-2">
            {assistants.isLoading && <Skeleton className="h-16" />}
            {assistants.data?.length === 0 && <EmptyState title="No assistants yet" />}
            {assistants.data?.slice(0, 5).map((a) => (
              <Link
                key={a.id}
                href={`/assistants/${a.id}`}
                className="rounded-md border p-3 hover:bg-accent/50"
              >
                <p className="font-medium">{a.name}</p>
                <p className="text-xs text-muted-foreground">
                  {a.mode === "agent" ? "Agent" : "Chat"} · {a.model}
                </p>
              </Link>
            ))}
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle className="flex items-center gap-2">
              <MessagesSquare className="size-4" /> Recent conversations
            </CardTitle>
            <Link href="/chat" className="text-sm text-primary hover:underline">
              Open chat
            </Link>
          </CardHeader>
          <CardContent className="grid gap-2">
            {conversations.isLoading && <Skeleton className="h-16" />}
            {conversations.data?.items.length === 0 && <EmptyState title="No conversations yet" />}
            {conversations.data?.items.slice(0, 5).map((c) => (
              <Link key={c.id} href={`/chat/${c.id}`} className="rounded-md border p-3 hover:bg-accent/50">
                <p className="truncate font-medium">{c.title}</p>
                <p className="text-xs text-muted-foreground">{formatRelative(c.last_message_at)}</p>
              </Link>
            ))}
          </CardContent>
        </Card>
      </div>
    </>
  );
}
