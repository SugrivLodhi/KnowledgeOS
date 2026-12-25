"use client";

import { Plus } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { buttonVariants } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/feedback";
import { Input } from "@/components/ui/input";
import { useConversations } from "@/lib/queries";
import { cn, formatRelative } from "@/lib/utils";

export function ChatSidebar() {
  const { conversationId } = useParams<{ conversationId?: string }>();
  const [q, setQ] = useState("");
  const list = useConversations();
  const items = (list.data?.items ?? []).filter((c) => !q || c.title.toLowerCase().includes(q.toLowerCase()));
  return (
    <aside
      className="flex w-full flex-col gap-3 md:w-72 md:shrink-0 md:border-r md:pr-4"
      aria-label="Conversations"
    >
      <Link href="/chat" className={buttonVariants({ variant: "outline" })}>
        <Plus /> New conversation
      </Link>
      <Input
        placeholder="Filter conversations"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        aria-label="Filter conversations"
      />
      <nav className="grid max-h-[calc(100vh-14rem)] gap-0.5 overflow-y-auto">
        {list.isLoading && <Skeleton className="h-24" />}
        {items.map((c) => (
          <Link
            key={c.id}
            href={`/chat/${c.id}`}
            aria-current={c.id === conversationId ? "page" : undefined}
            className={cn(
              "rounded-md px-3 py-2 text-sm hover:bg-accent/60",
              c.id === conversationId && "bg-accent font-medium",
            )}
          >
            <p className="truncate">{c.title}</p>
            <p className="text-xs text-muted-foreground">{formatRelative(c.last_message_at)}</p>
          </Link>
        ))}
        {list.data && items.length === 0 && (
          <p className="px-3 text-sm text-muted-foreground">No conversations.</p>
        )}
      </nav>
    </aside>
  );
}
