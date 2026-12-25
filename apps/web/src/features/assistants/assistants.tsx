"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bot, MessagesSquare, Plus, Sparkles, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, PageHeader, PageSkeleton, Skeleton } from "@/components/ui/feedback";
import { api } from "@/lib/api";
import { useCurrentWorkspace } from "@/lib/auth";
import { useAssistant, useAssistants, useModels, useOrgKey } from "@/lib/queries";
import type { Assistant, AssistantCreate, Conversation } from "@/lib/types";
import { AssistantForm, defaultsFrom } from "./assistant-form";

export function useStartChat() {
  const router = useRouter();
  return useMutation({
    mutationFn: (assistantId: string) =>
      api<Conversation>(`/assistants/${assistantId}/conversations`, { method: "POST", body: {} }),
    onSuccess: (c) => router.push(`/chat/${c.id}`),
  });
}

export function AssistantsView() {
  const { workspace } = useCurrentWorkspace();
  const assistants = useAssistants();
  const start = useStartChat();
  return (
    <>
      <PageHeader
        title="Assistants"
        description={`Configured assistants in ${workspace?.name ?? "this workspace"}.`}
        actions={
          <Link href="/assistants/new" className={buttonVariants()}>
            <Plus /> New assistant
          </Link>
        }
      />
      {assistants.isError && <ErrorState error={assistants.error} />}
      {assistants.isLoading && <Skeleton className="h-32" />}
      {assistants.data?.length === 0 && (
        <EmptyState
          icon={<Sparkles className="size-8" />}
          title="No assistants yet"
          description="Create a chat assistant over your knowledge bases, or an agent that can use tools."
        />
      )}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {assistants.data?.map((a) => (
          <Card key={a.id} className="flex flex-col">
            <CardHeader className="flex-1">
              <div className="flex items-center justify-between gap-2">
                <CardTitle>
                  <Link href={`/assistants/${a.id}`} className="hover:underline">
                    {a.name}
                  </Link>
                </CardTitle>
                <Badge variant={a.mode === "agent" ? "warning" : "secondary"}>
                  {a.mode === "agent" ? <Bot className="size-3" /> : <Sparkles className="size-3" />}
                  {a.mode}
                </Badge>
              </div>
              <CardDescription className="line-clamp-2">{a.description || "No description"}</CardDescription>
              <p className="pt-1 text-xs text-muted-foreground">
                {a.model} · {a.knowledge_base_ids?.length ?? 0} knowledge bases
                {a.mode === "agent" ? ` · ${a.builtin_tools.length + (a.tool_ids?.length ?? 0)} tools` : ""}
              </p>
            </CardHeader>
            <CardFooter>
              <Button
                size="sm"
                onClick={() => start.mutate(a.id)}
                loading={start.isPending && start.variables === a.id}
              >
                <MessagesSquare /> Chat
              </Button>
              <Link
                href={`/assistants/${a.id}`}
                className={buttonVariants({ size: "sm", variant: "outline" })}
              >
                Configure
              </Link>
            </CardFooter>
          </Card>
        ))}
      </div>
    </>
  );
}

export function NewAssistantView() {
  const { workspace } = useCurrentWorkspace();
  const models = useModels();
  const qc = useQueryClient();
  const org = useOrgKey();
  const router = useRouter();
  const create = useMutation({
    mutationFn: (body: AssistantCreate) =>
      api<Assistant>(`/workspaces/${workspace!.id}/assistants`, { method: "POST", body }),
    onSuccess: (a) => {
      toast.success("Assistant created");
      void qc.invalidateQueries({ queryKey: [org, "assistants"] });
      router.push(`/assistants/${a.id}`);
    },
  });
  if (!models.data || !workspace) return <PageSkeleton />;
  return (
    <>
      <PageHeader title="New assistant" description={`In workspace ${workspace.name}`} />
      <AssistantForm
        initial={defaultsFrom(undefined, models.data.default)}
        submitLabel="Create assistant"
        pending={create.isPending}
        onSubmit={(body) => create.mutate(body)}
      />
    </>
  );
}

export function EditAssistantView({ id }: { id: string }) {
  const assistant = useAssistant(id);
  const models = useModels();
  const qc = useQueryClient();
  const org = useOrgKey();
  const router = useRouter();
  const start = useStartChat();
  const save = useMutation({
    mutationFn: (body: AssistantCreate) => api<Assistant>(`/assistants/${id}`, { method: "PATCH", body }),
    onSuccess: (a) => {
      toast.success("Saved");
      qc.setQueryData([org, "assistant", id], a);
      void qc.invalidateQueries({ queryKey: [org, "assistants"] });
    },
  });
  const remove = useMutation({
    mutationFn: () => api(`/assistants/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      toast.success("Assistant deleted");
      void qc.invalidateQueries({ queryKey: [org, "assistants"] });
      router.push("/assistants");
    },
  });
  if (assistant.isError) return <ErrorState error={assistant.error} />;
  if (!assistant.data || !models.data) return <PageSkeleton />;
  const a = assistant.data;
  return (
    <>
      <PageHeader
        title={a.name}
        description={`${a.mode === "agent" ? "Agent" : "Chat"} assistant`}
        actions={
          <>
            <Button onClick={() => start.mutate(a.id)} loading={start.isPending}>
              <MessagesSquare /> Start chat
            </Button>
            <Button
              variant="destructive"
              loading={remove.isPending}
              onClick={() => window.confirm(`Delete “${a.name}”?`) && remove.mutate()}
            >
              <Trash2 /> Delete
            </Button>
          </>
        }
      />
      <AssistantForm
        key={a.updated_at}
        initial={defaultsFrom(a, models.data.default)}
        submitLabel="Save changes"
        pending={save.isPending}
        onSubmit={(body) => save.mutate(body)}
      />
    </>
  );
}
