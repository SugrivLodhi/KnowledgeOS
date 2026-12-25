"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Brain, Trash2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, ErrorState, PageHeader, Skeleton } from "@/components/ui/feedback";
import { Textarea } from "@/components/ui/input";
import { api } from "@/lib/api";
import { useAssistants, useOrgKey } from "@/lib/queries";
import type { Memory } from "@/lib/types";
import { formatDate } from "@/lib/utils";

export function MemoryView() {
  const org = useOrgKey();
  const qc = useQueryClient();
  const assistants = useAssistants();
  const names = new Map(assistants.data?.map((a) => [a.id, a.name]));
  const [content, setContent] = useState("");
  const list = useQuery({ queryKey: [org, "memory"], queryFn: () => api<Memory[]>("/memory") });
  const refresh = () => qc.invalidateQueries({ queryKey: [org, "memory"] });
  const add = useMutation({
    mutationFn: () => api("/memory", { method: "POST", body: { content } }),
    onSuccess: () => {
      setContent("");
      void refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api(`/memory/${id}`, { method: "DELETE" }),
    onSuccess: () => void refresh(),
  });
  const clear = useMutation({
    mutationFn: () => api<{ deleted: number }>("/memory", { method: "DELETE" }),
    onSuccess: (r) => {
      toast.success(`Deleted ${r.deleted} memories`);
      void refresh();
    },
  });
  return (
    <>
      <PageHeader
        title="Memory"
        description="Long-term facts assistants with memory enabled may recall for you. Private to you; delete anything at any time."
        actions={
          !!list.data?.length && (
            <Button
              variant="outline"
              loading={clear.isPending}
              onClick={() =>
                window.confirm("Delete all of your memories in this organization?") && clear.mutate()
              }
            >
              <Trash2 /> Delete all
            </Button>
          )
        }
      />
      <Card className="mb-6">
        <CardHeader>
          <CardTitle>Add a memory</CardTitle>
          <CardDescription>
            For example: “I prefer answers in bullet points” or “I work in the Berlin office”.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form
            className="grid gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (content.trim()) add.mutate();
            }}
          >
            <Textarea
              value={content}
              onChange={(e) => setContent(e.target.value)}
              rows={2}
              maxLength={2000}
              aria-label="Memory content"
            />
            <Button type="submit" loading={add.isPending} className="justify-self-start">
              Save memory
            </Button>
          </form>
        </CardContent>
      </Card>
      {list.isError && <ErrorState error={list.error} />}
      {list.isLoading && <Skeleton className="h-32" />}
      {list.data?.length === 0 && (
        <EmptyState icon={<Brain className="size-8" />} title="No memories stored" />
      )}
      <ul className="grid gap-2">
        {list.data?.map((m) => (
          <li key={m.id} className="flex items-start justify-between gap-3 rounded-lg border p-3">
            <div className="grid gap-1">
              <p className="text-sm">{m.content}</p>
              <p className="text-xs text-muted-foreground">
                {m.source === "agent" ? "Remembered by an assistant" : "Added by you"}
                {m.assistant_id ? ` · ${names.get(m.assistant_id) ?? "assistant"}` : ""} ·{" "}
                {formatDate(m.created_at)}
                {m.expires_at ? ` · expires ${formatDate(m.expires_at)}` : ""}
              </p>
            </div>
            <Button
              size="icon"
              variant="ghost"
              aria-label="Delete memory"
              onClick={() => remove.mutate(m.id)}
            >
              <Trash2 />
            </Button>
          </li>
        ))}
      </ul>
    </>
  );
}
