import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Citation } from "@/lib/types";
import { CitedText, splitCitations } from "./citations";
import { reduceEvent, type LiveTurn } from "./use-chat-stream";

vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

const base: LiveTurn = {
  question: "q",
  text: "",
  citations: [],
  sources: 0,
  status: "streaming",
  tools: [],
  approvals: [],
};

describe("splitCitations", () => {
  it("splits markers into numbers", () => {
    expect(splitCitations("Leave is 25 days [1] and carries over [2].")).toEqual([
      "Leave is 25 days ",
      1,
      " and carries over ",
      2,
      ".",
    ]);
  });
  it("leaves text without markers intact and ignores non-numeric brackets", () => {
    expect(splitCitations("See [note] here")).toEqual(["See [note] here"]);
  });
});

describe("reduceEvent", () => {
  it("accumulates a chat turn", () => {
    let t = reduceEvent(base, { event: "retrieval", data: { sources: [{}, {}] } });
    t = reduceEvent(t, { event: "delta", data: { text: "Hello " } });
    t = reduceEvent(t, { event: "delta", data: { text: "world [1]" } });
    t = reduceEvent(t, { event: "citations", data: { citations: [{ index: 1 }] } });
    t = reduceEvent(t, { event: "done", data: {} });
    expect(t).toMatchObject({
      sources: 2,
      text: "Hello world [1]",
      status: "done",
      citations: [{ index: 1 }],
    });
  });

  it("tracks tool calls, results and approval pauses with the SSE id", () => {
    let t = reduceEvent(base, { event: "run", data: { run_id: "r1" } });
    t = reduceEvent(t, {
      event: "tool_call",
      data: { call_id: "c1", tool: "knowledge_search", arguments: { q: "x" } },
    });
    t = reduceEvent(t, { event: "tool_result", data: { call_id: "c1", ok: true, preview: "3 results" } });
    t = reduceEvent(t, {
      event: "approval_required",
      id: "1700-0",
      data: { approvals: [{ approval_id: "a1", tool: "http_post", arguments: {} }] },
    });
    expect(t.tools).toEqual([
      { callId: "c1", tool: "knowledge_search", arguments: { q: "x" }, ok: true, preview: "3 results" },
    ]);
    expect(t).toMatchObject({ status: "awaiting_approval", runId: "r1", pauseId: "1700-0" });
    expect(t.approvals).toHaveLength(1);
    const done = reduceEvent(t, { event: "done", data: { content: "Final" } });
    expect(done).toMatchObject({ status: "done", text: "Final", approvals: [] });
  });

  it("maps failures and cancellation to an error state", () => {
    expect(reduceEvent(base, { event: "error", data: { detail: "quota exceeded" } })).toMatchObject({
      status: "error",
      error: "quota exceeded",
    });
    expect(reduceEvent(base, { event: "cancelled", data: {} }).status).toBe("error");
    expect(reduceEvent(base, { event: "status", data: { status: "failed" } }).status).toBe("error");
    expect(reduceEvent(base, { event: "unknown", data: {} })).toBe(base);
  });
});

describe("CitedText", () => {
  const citations = [
    {
      source_id: 1,
      document_id: "d1",
      document_title: "hr-leave-policy.md",
      chunk_id: "c1",
      page_number: 2,
      section_path: "Annual leave",
      snippet: "25 days of annual leave",
    },
  ] as unknown as Citation[];

  it("renders citation chips that open the source drawer", async () => {
    render(<CitedText text="Employees get 25 days [1]. Unknown [9]." citations={citations} />);
    const chip = screen.getByRole("button", { name: /source 1/i });
    await userEvent.click(chip);
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("[1] hr-leave-policy.md");
    expect(dialog).toHaveTextContent("Page 2 · Annual leave");
    expect(dialog).toHaveTextContent("25 days of annual leave");
    expect(screen.getByRole("link", { name: /open document/i })).toHaveAttribute("href", "/documents/d1");
    expect(screen.queryByRole("button", { name: /source 9/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Unknown \[9\]/)).toBeInTheDocument();
  });
});
