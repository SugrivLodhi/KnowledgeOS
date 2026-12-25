"use client";

/**
 * Chat turn state machine driven by the SSE stream.
 * Chat mode:   retrieval → delta* → citations → done
 * Agent mode:  run → status/model/tool_call/tool_result* → approval_required | done | error
 * After an approval decision the hook follows /agent-runs/{id}/events?after=<pause id>.
 */
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useRef, useState } from "react";
import { api, ApiError, streamSSE, type SseEvent } from "@/lib/api";
import { useOrgKey } from "@/lib/queries";
import type { Citation } from "@/lib/types";

export interface ToolActivity {
  callId: string;
  tool: string;
  arguments: unknown;
  ok?: boolean;
  preview?: string;
}

export interface PendingApproval {
  approval_id: string;
  tool: string;
  arguments: unknown;
}

export interface LiveTurn {
  question: string;
  text: string;
  citations: Citation[];
  sources: number;
  status: "streaming" | "awaiting_approval" | "done" | "error";
  error?: string;
  runId?: string;
  pauseId?: string;
  tools: ToolActivity[];
  approvals: PendingApproval[];
}

export function reduceEvent(turn: LiveTurn, e: SseEvent): LiveTurn {
  const d = (e.data ?? {}) as Record<string, unknown>;
  switch (e.event) {
    case "retrieval":
      return { ...turn, sources: Array.isArray(d.sources) ? d.sources.length : 0 };
    case "delta":
      return { ...turn, text: turn.text + String(d.text ?? "") };
    case "citations":
      return { ...turn, citations: (d.citations as Citation[]) ?? [] };
    case "run":
      return { ...turn, runId: String(d.run_id) };
    case "tool_call":
      return {
        ...turn,
        tools: [
          ...turn.tools,
          { callId: String(d.call_id ?? turn.tools.length), tool: String(d.tool), arguments: d.arguments },
        ],
      };
    case "tool_result":
      return {
        ...turn,
        tools: turn.tools.map((t) =>
          t.callId === String(d.call_id) ? { ...t, ok: Boolean(d.ok), preview: String(d.preview ?? "") } : t,
        ),
      };
    case "approval_required":
      return {
        ...turn,
        status: "awaiting_approval",
        runId: String(d.run_id ?? turn.runId),
        pauseId: e.id,
        approvals: (d.approvals as PendingApproval[]) ?? [],
      };
    case "done":
      return {
        ...turn,
        status: "done",
        text: String(d.content ?? turn.text),
        citations: (d.citations as Citation[] | undefined) ?? turn.citations,
        approvals: [],
      };
    case "error":
      return { ...turn, status: "error", error: String(d.detail ?? "The assistant failed to respond.") };
    case "cancelled":
      return { ...turn, status: "error", error: "The run was cancelled." };
    case "status":
      if (d.status === "failed") return { ...turn, status: "error", error: "The run failed." };
      if (d.status === "completed" && turn.status === "streaming") return { ...turn, status: "done" };
      return turn;
    default:
      return turn;
  }
}

export function useChatStream(conversationId: string) {
  const [turn, setTurn] = useState<LiveTurn | null>(null);
  const ref = useRef<LiveTurn | null>(null);
  const abort = useRef<AbortController | null>(null);
  const qc = useQueryClient();
  const org = useOrgKey();

  const update = useCallback((fn: (t: LiveTurn) => LiveTurn) => {
    if (!ref.current) return;
    ref.current = fn(ref.current);
    setTurn(ref.current);
  }, []);

  const finish = useCallback(() => {
    void qc.invalidateQueries({ queryKey: [org, "conversation", conversationId] });
    void qc.invalidateQueries({ queryKey: [org, "conversations"] });
  }, [qc, org, conversationId]);

  const consume = useCallback(
    async (path: string, opts: Omit<Parameters<typeof streamSSE>[1], "onEvent">) => {
      abort.current?.abort();
      const ctrl = new AbortController();
      abort.current = ctrl;
      try {
        await streamSSE(path, {
          ...opts,
          signal: ctrl.signal,
          onEvent: (e) => update((t) => reduceEvent(t, e)),
        });
        update((t) => (t.status === "streaming" ? { ...t, status: "done" } : t));
      } catch (e) {
        if (ctrl.signal.aborted) return;
        const message = e instanceof ApiError ? e.message : "Connection lost while streaming the reply.";
        update((t) => ({ ...t, status: "error", error: message }));
      } finally {
        if (ref.current?.status !== "awaiting_approval") finish();
      }
    },
    [finish, update],
  );

  const send = useCallback(
    async (question: string) => {
      ref.current = {
        question,
        text: "",
        citations: [],
        sources: 0,
        status: "streaming",
        tools: [],
        approvals: [],
      };
      setTurn(ref.current);
      await consume(`/conversations/${conversationId}/messages`, {
        method: "POST",
        body: { content: question },
      });
    },
    [consume, conversationId],
  );

  const decide = useCallback(
    async (approve: boolean, reason?: string) => {
      const current = ref.current;
      if (!current?.runId) return;
      try {
        for (const a of current.approvals) {
          await api(`/agent-runs/${current.runId}/approvals/${a.approval_id}`, {
            method: "POST",
            body: { approve, reason: reason || undefined },
          });
        }
      } catch (e) {
        update((t) => ({ ...t, status: "error", error: e instanceof Error ? e.message : "Decision failed" }));
        return;
      }
      update((t) => ({ ...t, status: "streaming", approvals: [] }));
      await consume(`/agent-runs/${current.runId}/events`, { query: { after: current.pauseId ?? "0" } });
    },
    [consume, update],
  );

  const reset = useCallback(() => {
    abort.current?.abort();
    ref.current = null;
    setTurn(null);
  }, []);

  return { turn, send, decide, reset, busy: turn?.status === "streaming" };
}
