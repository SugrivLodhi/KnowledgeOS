"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, RefreshCw, RotateCcw, Trash2, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import { StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, PageHeader, PageSkeleton, Skeleton } from "@/components/ui/feedback";
import { Checkbox, Input, NativeSelect } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, rawRequest } from "@/lib/api";
import { useDocument, useKnowledgeBase, useOrgKey } from "@/lib/queries";
import type { Chunk, DocumentDetail, IngestionJob, PermissionGrant, WorkspaceMember } from "@/lib/types";
import { formatBytes, formatDate, formatRelative } from "@/lib/utils";

async function download(docId: string, versionId: string, filename: string) {
  const res = await rawRequest(`/documents/${docId}/download`, { query: { version_id: versionId } });
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function Chunks({ docId }: { docId: string }) {
  const org = useOrgKey();
  const [offset, setOffset] = useState(0);
  const limit = 20;
  const q = useQuery({
    queryKey: [org, "chunks", docId, offset],
    queryFn: () => api<Chunk[]>(`/documents/${docId}/chunks`, { query: { offset, limit } }),
  });
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data) return <Skeleton className="h-40" />;
  if (q.data.length === 0 && offset === 0)
    return <EmptyState title="No chunks yet" description="Chunks appear once ingestion completes." />;
  return (
    <div className="grid gap-2">
      {q.data.map((c) => (
        <div key={c.id} className="rounded-md border p-3">
          <p className="mb-1 text-xs text-muted-foreground">
            #{c.chunk_index} · {c.token_count} tokens
            {c.page_number ? ` · page ${c.page_number}` : ""}
            {c.section_path ? ` · ${c.section_path}` : ""}
          </p>
          <p className="whitespace-pre-wrap text-sm">{c.content}</p>
        </div>
      ))}
      <div className="flex justify-end gap-2">
        <Button
          variant="outline"
          size="sm"
          disabled={offset === 0}
          onClick={() => setOffset(Math.max(0, offset - limit))}
        >
          Previous
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={q.data.length < limit}
          onClick={() => setOffset(offset + limit)}
        >
          Next
        </Button>
      </div>
    </div>
  );
}

function Jobs({ docId }: { docId: string }) {
  const org = useOrgKey();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: [org, "jobs", docId],
    queryFn: () => api<IngestionJob[]>(`/documents/${docId}/ingestion-jobs`),
    refetchInterval: (query) =>
      query.state.data?.some((j) => ["queued", "running"].includes(j.status)) ? 2000 : false,
  });
  const retry = useMutation({
    mutationFn: (jobId: string) => api(`/ingestion-jobs/${jobId}/retry`, { method: "POST" }),
    onSuccess: () => {
      toast.success("Retry queued");
      void qc.invalidateQueries({ queryKey: [org, "jobs", docId] });
      void qc.invalidateQueries({ queryKey: [org, "document", docId] });
    },
  });
  if (!q.data) return <Skeleton className="h-24" />;
  return (
    <Table>
      <THead>
        <tr>
          <TH>Started</TH>
          <TH>Status</TH>
          <TH>Attempts</TH>
          <TH>Error</TH>
          <TH />
        </tr>
      </THead>
      <TBody>
        {q.data.map((j) => (
          <TR key={j.id}>
            <TD className="whitespace-nowrap">{formatDate(j.started_at ?? j.created_at)}</TD>
            <TD>
              <StatusBadge status={j.status} />
            </TD>
            <TD>{j.attempts}</TD>
            <TD className="max-w-md text-xs text-destructive">{j.error}</TD>
            <TD>
              {j.status === "failed" && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => retry.mutate(j.id)}
                  loading={retry.isPending}
                >
                  <RotateCcw /> Retry
                </Button>
              )}
            </TD>
          </TR>
        ))}
      </TBody>
    </Table>
  );
}

function Access({ doc, workspaceId }: { doc: DocumentDetail; workspaceId: string }) {
  const org = useOrgKey();
  const qc = useQueryClient();
  const grants = useQuery({
    queryKey: [org, "doc-perms", doc.id],
    queryFn: () => api<PermissionGrant[]>(`/documents/${doc.id}/permissions`),
  });
  const members = useQuery({
    queryKey: [org, "ws-members", workspaceId],
    queryFn: () => api<WorkspaceMember[]>(`/workspaces/${workspaceId}/members`),
  });
  const [pick, setPick] = useState("");
  const toggle = useMutation({
    mutationFn: (restricted: boolean) =>
      api(`/documents/${doc.id}`, { method: "PATCH", body: { restricted } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: [org, "document", doc.id] }),
  });
  const save = useMutation({
    mutationFn: (next: PermissionGrant[]) =>
      api<PermissionGrant[]>(`/documents/${doc.id}/permissions`, { method: "PUT", body: next }),
    onSuccess: (data) => qc.setQueryData([org, "doc-perms", doc.id], data),
  });
  const list = grants.data ?? [];
  const label = (g: PermissionGrant) =>
    g.user_id
      ? (members.data?.find((m) => m.user_id === g.user_id)?.email ?? g.user_id)
      : `All workspace ${g.role}s`;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Access</CardTitle>
        <CardDescription>
          Unrestricted documents are visible to everyone who can read this knowledge base. Restricted
          documents are visible only to the grants below and workspace admins. Retrieval and agents enforce
          this server-side.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        <Checkbox
          id="restricted"
          label="Restricted document"
          checked={doc.restricted}
          disabled={toggle.isPending}
          onChange={(e) => toggle.mutate(e.target.checked)}
        />
        {doc.restricted && (
          <>
            <ul className="grid gap-1">
              {list.length === 0 && <li className="text-sm text-muted-foreground">No grants yet.</li>}
              {list.map((g, i) => (
                <li
                  key={i}
                  className="flex items-center justify-between rounded-md border px-3 py-1.5 text-sm"
                >
                  {label(g)}
                  <button
                    aria-label={`Remove ${label(g)}`}
                    className="rounded p-1 hover:bg-accent"
                    onClick={() => save.mutate(list.filter((_, j) => j !== i))}
                  >
                    <X className="size-4" />
                  </button>
                </li>
              ))}
            </ul>
            <div className="flex flex-wrap gap-2">
              <NativeSelect
                value={pick}
                onChange={(e) => setPick(e.target.value)}
                className="max-w-xs"
                aria-label="Grant access to"
              >
                <option value="">Grant access to…</option>
                <optgroup label="Workspace roles">
                  <option value="role:editor">All editors</option>
                  <option value="role:viewer">All viewers</option>
                </optgroup>
                <optgroup label="People">
                  {members.data?.map((m) => (
                    <option key={m.user_id} value={`user:${m.user_id}`}>
                      {m.email}
                    </option>
                  ))}
                </optgroup>
              </NativeSelect>
              <Button
                variant="outline"
                disabled={!pick}
                loading={save.isPending}
                onClick={() => {
                  const [kind, value] = pick.split(":");
                  const grant: PermissionGrant =
                    kind === "user" ? { user_id: value } : { role: value as PermissionGrant["role"] };
                  save.mutate([...list, grant]);
                  setPick("");
                }}
              >
                Add grant
              </Button>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}

function Details({ doc }: { doc: DocumentDetail }) {
  const org = useOrgKey();
  const qc = useQueryClient();
  const [title, setTitle] = useState(doc.title);
  const [tags, setTags] = useState(doc.tags.join(", "));
  const save = useMutation({
    mutationFn: () =>
      api(`/documents/${doc.id}`, {
        method: "PATCH",
        body: {
          title,
          tags: tags
            .split(",")
            .map((t) => t.trim())
            .filter(Boolean),
        },
      }),
    onSuccess: () => {
      toast.success("Saved");
      void qc.invalidateQueries({ queryKey: [org, "document", doc.id] });
    },
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Details</CardTitle>
      </CardHeader>
      <CardContent className="grid gap-3">
        <label className="grid gap-1 text-sm">
          Title
          <Input value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label className="grid gap-1 text-sm">
          Tags
          <Input value={tags} onChange={(e) => setTags(e.target.value)} placeholder="comma separated" />
        </label>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          <dt className="text-muted-foreground">Source</dt>
          <dd className="truncate">{doc.source_type === "url" ? doc.source_uri : "upload"}</dd>
          <dt className="text-muted-foreground">Created</dt>
          <dd>{formatDate(doc.created_at)}</dd>
          {doc.current_version?.page_count != null && (
            <>
              <dt className="text-muted-foreground">Pages</dt>
              <dd>{doc.current_version.page_count}</dd>
            </>
          )}
        </dl>
        <Button className="justify-self-start" onClick={() => save.mutate()} loading={save.isPending}>
          Save
        </Button>
      </CardContent>
    </Card>
  );
}

export function DocumentView({ id }: { id: string }) {
  const doc = useDocument(id, { poll: true });
  const kb = useKnowledgeBase(doc.data?.knowledge_base_id ?? "");
  const org = useOrgKey();
  const qc = useQueryClient();
  const router = useRouter();
  const reindex = useMutation({
    mutationFn: () => api(`/documents/${id}/reindex`, { method: "POST" }),
    onSuccess: () => {
      toast.success("Reindex queued");
      void qc.invalidateQueries({ queryKey: [org, "document", id] });
    },
  });
  const remove = useMutation({
    mutationFn: () => api(`/documents/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Document deleted");
      router.push(`/knowledge/${doc.data?.knowledge_base_id}`);
    },
  });
  if (doc.isError) return <ErrorState error={doc.error} retry={() => doc.refetch()} />;
  if (!doc.data) return <PageSkeleton />;
  const d = doc.data;
  return (
    <>
      <PageHeader
        title={d.title}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={d.status} />
            <Link href={`/knowledge/${d.knowledge_base_id}`} className="hover:underline">
              {kb.data?.name ?? "Knowledge base"}
            </Link>
            · updated {formatRelative(d.updated_at)}
          </span>
        }
        actions={
          <>
            <Button variant="outline" onClick={() => reindex.mutate()} loading={reindex.isPending}>
              <RefreshCw /> Reindex
            </Button>
            <Button
              variant="destructive"
              loading={remove.isPending}
              onClick={() => window.confirm(`Delete “${d.title}”?`) && remove.mutate()}
            >
              <Trash2 /> Delete
            </Button>
          </>
        }
      />
      {d.current_version?.error && (
        <div
          role="alert"
          className="mb-4 rounded-md border border-destructive/40 bg-destructive/5 p-3 text-sm"
        >
          Ingestion failed: {d.current_version.error}
        </div>
      )}
      <Tabs defaultValue="overview">
        <TabsList>
          <TabsTrigger value="overview">Overview</TabsTrigger>
          <TabsTrigger value="chunks">Chunks</TabsTrigger>
          <TabsTrigger value="versions">Versions</TabsTrigger>
          <TabsTrigger value="jobs">Ingestion jobs</TabsTrigger>
        </TabsList>
        <TabsContent value="overview" className="grid gap-4 lg:grid-cols-2">
          <Details key={d.updated_at} doc={d} />
          {kb.data && <Access doc={d} workspaceId={kb.data.workspace_id} />}
        </TabsContent>
        <TabsContent value="chunks">
          <Chunks docId={id} />
        </TabsContent>
        <TabsContent value="versions">
          <Table>
            <THead>
              <tr>
                <TH>Version</TH>
                <TH>File</TH>
                <TH>Size</TH>
                <TH>Status</TH>
                <TH>Chunks</TH>
                <TH>Uploaded</TH>
                <TH />
              </tr>
            </THead>
            <TBody>
              {(d.versions ?? []).map((v) => (
                <TR key={v.id}>
                  <TD>
                    v{v.version_number}
                    {v.id === d.current_version_id && (
                      <span className="ml-1 text-xs text-primary">current</span>
                    )}
                  </TD>
                  <TD className="max-w-56 truncate">{v.filename}</TD>
                  <TD>{formatBytes(v.size_bytes)}</TD>
                  <TD>
                    <StatusBadge status={v.status} />
                  </TD>
                  <TD>{v.chunk_count}</TD>
                  <TD className="whitespace-nowrap">{formatDate(v.created_at)}</TD>
                  <TD>
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label={`Download version ${v.version_number}`}
                      onClick={() => void download(d.id, v.id, v.filename)}
                    >
                      <Download />
                    </Button>
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        </TabsContent>
        <TabsContent value="jobs">
          <Jobs docId={id} />
        </TabsContent>
      </Tabs>
    </>
  );
}
