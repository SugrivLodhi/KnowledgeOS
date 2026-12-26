"use client";

/** Shared TanStack Query hooks. Query keys are scoped by org so switching tenants never shows stale data. */
import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { useAuth, useCurrentWorkspace } from "./auth";
import type {
  AgentRun,
  AgentRunDetail,
  Assistant,
  Conversation,
  ConversationDetail,
  DocumentDetail,
  KnowledgeBase,
  McpServer,
  ModelsInfo,
  Page,
  Tool,
  ToolCatalogEntry,
} from "./types";

export function useOrgKey() {
  return useAuth().orgId ?? "none";
}

export function useKnowledgeBases() {
  const org = useOrgKey();
  const { workspace } = useCurrentWorkspace();
  return useQuery({
    queryKey: [org, "kbs", workspace?.id],
    queryFn: () => api<KnowledgeBase[]>(`/workspaces/${workspace!.id}/knowledge-bases`),
    enabled: !!workspace,
  });
}

export function useKnowledgeBase(id: string) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "kb", id],
    queryFn: () => api<KnowledgeBase>(`/knowledge-bases/${id}`),
    enabled: !!id,
  });
}

export function useDocument(id: string, opts: { poll?: boolean } = {}) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "document", id],
    queryFn: () => api<DocumentDetail>(`/documents/${id}`),
    refetchInterval: (q) =>
      opts.poll && q.state.data && ["pending", "processing"].includes(q.state.data.status) ? 2000 : false,
  });
}

export function useAssistants() {
  const org = useOrgKey();
  const { workspace } = useCurrentWorkspace();
  return useQuery({
    queryKey: [org, "assistants", workspace?.id],
    queryFn: () => api<Assistant[]>("/assistants", { query: { workspace_id: workspace?.id } }),
    enabled: !!workspace,
  });
}

export function useAssistant(id: string | undefined) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "assistant", id],
    queryFn: () => api<Assistant>(`/assistants/${id}`),
    enabled: !!id,
  });
}

export function useModels() {
  return useQuery({ queryKey: ["models"], queryFn: () => api<ModelsInfo>("/models"), staleTime: 300_000 });
}

export function useToolCatalog() {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "tool-catalog"],
    queryFn: () => api<ToolCatalogEntry[]>("/tools/catalog"),
  });
}

export function useTools() {
  const org = useOrgKey();
  return useQuery({ queryKey: [org, "tools"], queryFn: () => api<Tool[]>("/tools") });
}

export function useMcpServers() {
  const org = useOrgKey();
  return useQuery({ queryKey: [org, "mcp-servers"], queryFn: () => api<McpServer[]>("/mcp-servers") });
}

export function useConversations(assistantId?: string) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "conversations", assistantId ?? "all"],
    queryFn: () =>
      api<Page<Conversation>>("/conversations", { query: { assistant_id: assistantId, limit: 100 } }),
    placeholderData: keepPreviousData,
  });
}

/** Conversation list for the chat sidebar: server-side title search, loaded page by page. */
export function useConversationPages(q: string) {
  const org = useOrgKey();
  return useInfiniteQuery({
    queryKey: [org, "conversations", "pages", q],
    queryFn: ({ pageParam }) =>
      api<Page<Conversation>>("/conversations", {
        query: { q: q || undefined, cursor: pageParam, limit: 30 },
      }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    placeholderData: keepPreviousData,
  });
}

export function useConversation(id: string) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "conversation", id],
    queryFn: () => api<ConversationDetail>(`/conversations/${id}`),
  });
}

export function useAgentRuns(status?: string, cursor?: string | null) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "agent-runs", status ?? "all", cursor ?? null],
    queryFn: () =>
      api<Page<AgentRun>>("/agent-runs", { query: { status, cursor: cursor ?? undefined, limit: 25 } }),
    placeholderData: keepPreviousData,
    refetchInterval: 5000,
  });
}

export function useAgentRun(id: string) {
  const org = useOrgKey();
  return useQuery({
    queryKey: [org, "agent-run", id],
    queryFn: () => api<AgentRunDetail>(`/agent-runs/${id}`),
    refetchInterval: (q) =>
      q.state.data && ["queued", "running"].includes(q.state.data.status) ? 1500 : false,
  });
}
