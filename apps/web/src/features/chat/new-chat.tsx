"use client";

import { Bot, MessagesSquare, Sparkles } from "lucide-react";
import Link from "next/link";
import { buttonVariants } from "@/components/ui/button";
import { EmptyState, Skeleton } from "@/components/ui/feedback";
import { useStartChat } from "@/features/assistants/assistants";
import { useAssistants } from "@/lib/queries";

export function NewChatView() {
  const assistants = useAssistants();
  const start = useStartChat();
  return (
    <div className="grid gap-4">
      <div>
        <h1 className="text-xl font-semibold">Start a conversation</h1>
        <p className="text-sm text-muted-foreground">
          Choose an assistant. Answers cite the documents they come from.
        </p>
      </div>
      {assistants.isLoading && <Skeleton className="h-32" />}
      {assistants.data?.length === 0 && (
        <EmptyState
          icon={<MessagesSquare className="size-8" />}
          title="No assistants available"
          action={
            <Link href="/assistants/new" className={buttonVariants({ size: "sm" })}>
              Create an assistant
            </Link>
          }
        />
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        {assistants.data?.map((a) => (
          <button
            key={a.id}
            onClick={() => start.mutate(a.id)}
            disabled={start.isPending}
            className="flex items-start gap-3 rounded-lg border p-4 text-left transition-colors hover:border-primary/50 hover:bg-accent/40 disabled:opacity-60"
          >
            <span className="mt-0.5 rounded-md bg-primary/10 p-2 text-primary">
              {a.mode === "agent" ? <Bot className="size-4" /> : <Sparkles className="size-4" />}
            </span>
            <span className="grid gap-0.5">
              <span className="font-medium">{a.name}</span>
              <span className="line-clamp-2 text-sm text-muted-foreground">{a.description || a.model}</span>
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}
