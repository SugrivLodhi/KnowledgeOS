"use client";

import { Check, CircleAlert, Loader2, SendHorizontal, Wrench, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ErrorState, PageSkeleton } from "@/components/ui/feedback";
import { Input, Textarea } from "@/components/ui/input";
import { useAssistant, useConversation } from "@/lib/queries";
import type { Citation, Message } from "@/lib/types";
import { cn } from "@/lib/utils";
import { CitedText } from "./citations";
import { useChatStream, type LiveTurn, type ToolActivity } from "./use-chat-stream";

function Bubble({ role, children }: { role: "user" | "assistant"; children: React.ReactNode }) {
  return (
    <div className={cn("flex", role === "user" ? "justify-end" : "justify-start")}>
      <div
        className={cn(
          "max-w-[85%] rounded-2xl px-4 py-3 text-sm",
          role === "user" ? "bg-primary text-primary-foreground" : "border bg-card",
        )}
      >
        {children}
      </div>
    </div>
  );
}

function ToolTimeline({ tools }: { tools: ToolActivity[] }) {
  if (!tools.length) return null;
  return (
    <ul className="mb-2 grid gap-1" aria-label="Tool calls">
      {tools.map((t) => (
        <li key={t.callId} className="flex items-start gap-2 rounded-md bg-muted/60 px-2 py-1 text-xs">
          <Wrench className="mt-0.5 size-3 shrink-0" />
          <span className="min-w-0 flex-1">
            <span className="font-mono font-medium">{t.tool}</span>
            <span className="ml-1 truncate text-muted-foreground">{JSON.stringify(t.arguments)}</span>
          </span>
          {t.ok === undefined ? (
            <Loader2 className="size-3 animate-spin" aria-label="running" />
          ) : t.ok ? (
            <Check className="size-3 text-emerald-600" aria-label="succeeded" />
          ) : (
            <X className="size-3 text-destructive" aria-label="failed" />
          )}
        </li>
      ))}
    </ul>
  );
}

function ApprovalCard({
  turn,
  onDecide,
}: {
  turn: LiveTurn;
  onDecide: (approve: boolean, reason?: string) => void;
}) {
  const [reason, setReason] = useState("");
  return (
    <div
      role="alertdialog"
      aria-label="Approval required"
      className="mt-2 grid gap-3 rounded-lg border border-amber-500/50 bg-amber-500/5 p-3"
    >
      <p className="flex items-center gap-2 text-sm font-medium">
        <CircleAlert className="size-4 text-amber-600" /> The agent wants to run{" "}
        {turn.approvals.length === 1 ? "a tool" : `${turn.approvals.length} tools`} that require your approval
      </p>
      {turn.approvals.map((a) => (
        <div key={a.approval_id} className="rounded-md bg-background p-2 text-xs">
          <p className="font-mono font-medium">{a.tool}</p>
          <pre className="mt-1 overflow-x-auto whitespace-pre-wrap text-muted-foreground">
            {JSON.stringify(a.arguments, null, 2)}
          </pre>
        </div>
      ))}
      <Input
        placeholder="Reason (optional, recorded in the audit log)"
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        aria-label="Decision reason"
      />
      <div className="flex gap-2">
        <Button size="sm" onClick={() => onDecide(true, reason)}>
          <Check /> Approve
        </Button>
        <Button size="sm" variant="outline" onClick={() => onDecide(false, reason)}>
          <X /> Reject
        </Button>
      </div>
    </div>
  );
}

function StoredMessage({ m }: { m: Message }) {
  if (m.role === "user") return <Bubble role="user">{m.content}</Bubble>;
  const meta = m.metadata as { error?: string; model?: string };
  return (
    <Bubble role="assistant">
      <CitedText text={m.content} citations={(m.citations ?? []) as unknown as Citation[]} />
      <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-muted-foreground">
        {meta?.error && <span className="text-destructive">error: {meta.error}</span>}
        {m.agent_run_id && (
          <Link href={`/agents/runs/${m.agent_run_id}`} className="hover:underline">
            View agent run
          </Link>
        )}
      </div>
    </Bubble>
  );
}

function LiveMessage({ turn, onDecide }: { turn: LiveTurn; onDecide: (a: boolean, r?: string) => void }) {
  return (
    <>
      <Bubble role="user">{turn.question}</Bubble>
      <Bubble role="assistant">
        <ToolTimeline tools={turn.tools} />
        {turn.text ? (
          <CitedText text={turn.text} citations={turn.citations} />
        ) : turn.status === "streaming" ? (
          <span className="flex items-center gap-2 text-muted-foreground" aria-live="polite">
            <Loader2 className="size-4 animate-spin" />
            {turn.runId
              ? "Agent is working…"
              : turn.sources
                ? `Reading ${turn.sources} sources…`
                : "Searching knowledge…"}
          </span>
        ) : null}
        {turn.status === "awaiting_approval" && <ApprovalCard turn={turn} onDecide={onDecide} />}
        {turn.status === "error" && (
          <p role="alert" className="mt-2 text-sm text-destructive">
            {turn.error}
          </p>
        )}
        {turn.runId && (
          <Link
            href={`/agents/runs/${turn.runId}`}
            className="mt-2 block text-[11px] text-muted-foreground hover:underline"
          >
            View agent run
          </Link>
        )}
      </Bubble>
    </>
  );
}

export function ConversationView({ id }: { id: string }) {
  const conversation = useConversation(id);
  const assistant = useAssistant(conversation.data?.assistant_id);
  const { turn, send, decide, reset } = useChatStream(id);
  const [draft, setDraft] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  const messages = conversation.data?.messages ?? [];
  // Once the stored history includes the live turn's reply, stop rendering the live copy.
  const persisted =
    turn &&
    turn.status === "done" &&
    messages.at(-1)?.role === "assistant" &&
    messages.at(-2)?.content === turn.question;
  const busy = !!turn && (turn.status === "streaming" || turn.status === "awaiting_approval") && !persisted;

  useEffect(() => {
    if (persisted) reset();
  }, [persisted, reset]);
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length, turn?.text, turn?.status, turn?.tools.length]);

  if (conversation.isError)
    return <ErrorState error={conversation.error} retry={() => conversation.refetch()} />;
  if (!conversation.data) return <PageSkeleton />;

  const submit = () => {
    const q = draft.trim();
    if (!q || busy) return;
    setDraft("");
    void send(q);
  };

  return (
    <div className="flex min-h-[calc(100vh-8rem)] flex-1 flex-col">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b pb-3">
        <div className="min-w-0">
          <h1 className="truncate text-lg font-semibold">{conversation.data.title}</h1>
          {assistant.data && (
            <p className="text-xs text-muted-foreground">
              <Link href={`/assistants/${assistant.data.id}`} className="hover:underline">
                {assistant.data.name}
              </Link>{" "}
              <Badge variant={assistant.data.mode === "agent" ? "warning" : "secondary"} className="ml-1">
                {assistant.data.mode}
              </Badge>
            </p>
          )}
        </div>
      </div>
      <div className="grid flex-1 content-start gap-4 pb-4" aria-live="polite">
        {conversation.data.summary && (
          <details className="rounded-md border bg-muted/30 p-3 text-xs text-muted-foreground">
            <summary className="cursor-pointer">Earlier conversation summary</summary>
            <p className="mt-2 whitespace-pre-wrap">{conversation.data.summary}</p>
          </details>
        )}
        {messages.length === 0 && !turn && (
          <p className="py-10 text-center text-sm text-muted-foreground">Ask a question to get started.</p>
        )}
        {messages.map((m) => (
          <StoredMessage key={m.id} m={m} />
        ))}
        {turn && !persisted && <LiveMessage turn={turn} onDecide={(a, r) => void decide(a, r)} />}
        <div ref={endRef} />
      </div>
      <form
        className="sticky bottom-0 flex items-end gap-2 border-t bg-background pt-3"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <Textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              submit();
            }
          }}
          placeholder={
            busy ? "Waiting for the reply…" : "Ask a question (Enter to send, Shift+Enter for a new line)"
          }
          rows={2}
          maxLength={8000}
          className="min-h-12 flex-1 resize-none"
          aria-label="Message"
        />
        <Button type="submit" size="icon" disabled={busy || !draft.trim()} aria-label="Send">
          <SendHorizontal />
        </Button>
      </form>
    </div>
  );
}
