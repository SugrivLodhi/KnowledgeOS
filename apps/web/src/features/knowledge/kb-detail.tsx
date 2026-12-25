"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link2, RefreshCw, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, PageHeader, PageSkeleton } from "@/components/ui/feedback";
import { Input, NativeSelect } from "@/components/ui/input";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api } from "@/lib/api";
import { useKnowledgeBase, useOrgKey } from "@/lib/queries";
import type { Document, KnowledgeBase, Page, SearchResponse } from "@/lib/types";
import { formatBytes, formatRelative } from "@/lib/utils";
import { kbSchema, KbFormFields, type KbValues } from "./kb-list";
import { DocumentUploader } from "./upload";

function DocumentsTable({ kbId }: { kbId: string }) {
  const org = useOrgKey();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const cursor = cursors[cursors.length - 1];
  const docs = useQuery({
    queryKey: [org, "documents", kbId, q, status, cursor],
    queryFn: () =>
      api<Page<Document>>(`/knowledge-bases/${kbId}/documents`, { query: { q, status, cursor, limit: 25 } }),
    placeholderData: keepPreviousData,
    refetchInterval: (query) =>
      query.state.data?.items.some((d) => ["pending", "processing"].includes(d.status)) ? 2000 : false,
  });

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap gap-2">
        <Input
          placeholder="Search titles and tags"
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setCursors([null]);
          }}
          className="max-w-xs"
          aria-label="Search documents"
        />
        <NativeSelect
          value={status}
          onChange={(e) => {
            setStatus(e.target.value);
            setCursors([null]);
          }}
          className="w-40"
          aria-label="Filter by status"
        >
          <option value="">All statuses</option>
          <option value="ready">Ready</option>
          <option value="processing">Processing</option>
          <option value="pending">Pending</option>
          <option value="failed">Failed</option>
        </NativeSelect>
      </div>
      {docs.isError && <ErrorState error={docs.error} retry={() => docs.refetch()} />}
      {docs.data && docs.data.items.length === 0 ? (
        <EmptyState title="No documents" description="Upload files above to start indexing." />
      ) : (
        <Table>
          <THead>
            <tr>
              <TH>Title</TH>
              <TH>Status</TH>
              <TH>Version</TH>
              <TH>Size</TH>
              <TH>Chunks</TH>
              <TH>Updated</TH>
            </tr>
          </THead>
          <TBody>
            {docs.data?.items.map((d) => (
              <TR key={d.id}>
                <TD>
                  <Link href={`/documents/${d.id}`} className="font-medium text-primary hover:underline">
                    {d.title}
                  </Link>
                  <div className="mt-0.5 flex flex-wrap gap-1">
                    {d.restricted && <span className="text-xs text-amber-600">restricted</span>}
                    {d.tags.map((t) => (
                      <span key={t} className="rounded bg-muted px-1.5 text-xs text-muted-foreground">
                        {t}
                      </span>
                    ))}
                  </div>
                </TD>
                <TD>
                  <StatusBadge status={d.status} />
                  {d.current_version?.error && (
                    <p className="mt-1 max-w-56 text-xs text-destructive">{d.current_version.error}</p>
                  )}
                </TD>
                <TD>v{d.current_version?.version_number ?? "—"}</TD>
                <TD>{d.current_version ? formatBytes(d.current_version.size_bytes) : "—"}</TD>
                <TD>{d.current_version?.chunk_count ?? 0}</TD>
                <TD className="whitespace-nowrap text-muted-foreground">{formatRelative(d.updated_at)}</TD>
              </TR>
            ))}
          </TBody>
        </Table>
      )}
      <div className="flex justify-end gap-2">
        <Button
          variant="outline"
          size="sm"
          disabled={cursors.length <= 1}
          onClick={() => setCursors((c) => c.slice(0, -1))}
        >
          Previous
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={!docs.data?.next_cursor}
          onClick={() => setCursors((c) => [...c, docs.data!.next_cursor!])}
        >
          Next
        </Button>
      </div>
    </div>
  );
}

function UrlImport({ kbId }: { kbId: string }) {
  const [url, setUrl] = useState("");
  const qc = useQueryClient();
  const org = useOrgKey();
  const imp = useMutation({
    mutationFn: () => api(`/knowledge-bases/${kbId}/documents/import-url`, { method: "POST", body: { url } }),
    onSuccess: () => {
      toast.success("Page imported and queued for indexing");
      setUrl("");
      void qc.invalidateQueries({ queryKey: [org, "documents", kbId] });
    },
  });
  return (
    <form
      className="flex flex-wrap gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (url) imp.mutate();
      }}
    >
      <Input
        type="url"
        placeholder="https://example.com/page"
        value={url}
        onChange={(e) => setUrl(e.target.value)}
        className="max-w-md"
        aria-label="URL to import"
      />
      <Button type="submit" variant="outline" loading={imp.isPending}>
        <Link2 /> Import URL
      </Button>
    </form>
  );
}

function SearchPlayground({ kbId }: { kbId: string }) {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<"hybrid" | "semantic" | "keyword">("hybrid");
  const [rerank, setRerank] = useState(false);
  const search = useMutation({
    mutationFn: () =>
      api<SearchResponse>("/rag/search", {
        method: "POST",
        body: { query, knowledge_base_ids: [kbId], options: { mode, rerank, top_k: 8 } },
      }),
  });
  return (
    <div className="grid gap-4">
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (query.trim()) search.mutate();
        }}
      >
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Ask something to test retrieval…"
          className="min-w-64 flex-1"
          aria-label="Search query"
        />
        <NativeSelect
          value={mode}
          onChange={(e) => setMode(e.target.value as typeof mode)}
          className="w-36"
          aria-label="Retrieval mode"
        >
          <option value="hybrid">Hybrid</option>
          <option value="semantic">Semantic</option>
          <option value="keyword">Keyword</option>
        </NativeSelect>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={rerank} onChange={(e) => setRerank(e.target.checked)} /> Rerank
        </label>
        <Button type="submit" loading={search.isPending}>
          <Search /> Search
        </Button>
      </form>
      {search.data && (
        <div className="grid gap-2">
          <p className="text-xs text-muted-foreground">
            {search.data.results.length} results in {search.data.latency_ms} ms ({search.data.mode})
            {search.data.transformed_query && ` · rewritten as “${search.data.transformed_query}”`}
          </p>
          {search.data.results.map((r, i) => (
            <div key={r.chunk_id} className="rounded-md border p-3">
              <div className="mb-1 flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
                <span>
                  <span className="font-medium text-foreground">
                    {i + 1}. {r.document_title}
                  </span>
                  {r.page_number && ` · page ${r.page_number}`}
                  {r.section_path && ` · ${r.section_path}`}
                </span>
                <span className="tabular-nums">score {r.score.toFixed(4)}</span>
              </div>
              <p className="line-clamp-4 whitespace-pre-wrap text-sm">{r.content}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function KbSettings({ kb }: { kb: KnowledgeBase }) {
  const qc = useQueryClient();
  const org = useOrgKey();
  const router = useRouter();
  const cfg = kb.chunking_config as {
    strategy?: "heading" | "recursive";
    chunk_size?: number;
    chunk_overlap?: number;
  };
  const form = useForm<KbValues>({
    resolver: zodResolver(kbSchema),
    defaultValues: {
      name: kb.name,
      description: kb.description,
      strategy: cfg.strategy ?? "heading",
      chunk_size: cfg.chunk_size ?? 700,
      chunk_overlap: cfg.chunk_overlap ?? 100,
    },
  });
  const save = useMutation({
    mutationFn: (v: KbValues) =>
      api(`/knowledge-bases/${kb.id}`, {
        method: "PATCH",
        body: {
          name: v.name,
          description: v.description,
          chunking_config: { strategy: v.strategy, chunk_size: v.chunk_size, chunk_overlap: v.chunk_overlap },
        },
      }),
    onSuccess: () => {
      toast.success("Saved. Reindex to apply new chunking settings to existing documents.");
      void qc.invalidateQueries({ queryKey: [org, "kb", kb.id] });
    },
  });
  const reindex = useMutation({
    mutationFn: () => api<{ queued: number }>(`/knowledge-bases/${kb.id}/reindex`, { method: "POST" }),
    onSuccess: () => {
      toast.success("Reindexing started");
      void qc.invalidateQueries({ queryKey: [org, "documents", kb.id] });
    },
  });
  const remove = useMutation({
    mutationFn: () => api(`/knowledge-bases/${kb.id}`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Knowledge base deleted. It can be restored for 7 days.");
      void qc.invalidateQueries({ queryKey: [org, "kbs"] });
      router.push("/knowledge");
    },
  });
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle>Settings</CardTitle>
          <CardDescription>Embedding model: {kb.embedding_model}</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={form.handleSubmit((v) => save.mutate(v))} className="grid gap-4" noValidate>
            <KbFormFields form={form} />
            <Button type="submit" loading={save.isPending} className="justify-self-start">
              Save changes
            </Button>
          </form>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Maintenance</CardTitle>
          <CardDescription>Re-run ingestion or remove this knowledge base.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3">
          <Button
            variant="outline"
            onClick={() => reindex.mutate()}
            loading={reindex.isPending}
            className="justify-self-start"
          >
            <RefreshCw /> Reindex all documents
          </Button>
          <Button
            variant="destructive"
            className="justify-self-start"
            loading={remove.isPending}
            onClick={() => {
              if (
                window.confirm(
                  `Delete “${kb.name}”? Its documents become unavailable to assistants immediately.`,
                )
              )
                remove.mutate();
            }}
          >
            <Trash2 /> Delete knowledge base
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}

export function KnowledgeBaseView({ id }: { id: string }) {
  const kb = useKnowledgeBase(id);
  if (kb.isError) return <ErrorState error={kb.error} retry={() => kb.refetch()} />;
  if (!kb.data) return <PageSkeleton />;
  return (
    <>
      <PageHeader
        title={kb.data.name}
        description={kb.data.description || `${kb.data.document_count ?? 0} documents`}
        actions={
          <Link href="/knowledge" className="text-sm text-muted-foreground hover:underline">
            ← All knowledge bases
          </Link>
        }
      />
      <Tabs defaultValue="documents">
        <TabsList>
          <TabsTrigger value="documents">Documents</TabsTrigger>
          <TabsTrigger value="search">Search playground</TabsTrigger>
          <TabsTrigger value="settings">Settings</TabsTrigger>
        </TabsList>
        <TabsContent value="documents" className="grid gap-6">
          <Card>
            <CardHeader>
              <CardTitle>Add documents</CardTitle>
              <CardDescription>
                Uploading a file with an existing filename creates a new version. Identical content is
                skipped.
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4">
              <DocumentUploader kbId={id} />
              <UrlImport kbId={id} />
            </CardContent>
          </Card>
          <DocumentsTable kbId={id} />
        </TabsContent>
        <TabsContent value="search">
          <SearchPlayground kbId={id} />
        </TabsContent>
        <TabsContent value="settings">
          <KbSettings kb={kb.data} />
        </TabsContent>
      </Tabs>
    </>
  );
}
