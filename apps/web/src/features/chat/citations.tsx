"use client";

import Link from "next/link";
import { Fragment, useState } from "react";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import type { Citation } from "@/lib/types";

/** Split text on [n] citation markers so they can be rendered as interactive chips. Exported for tests. */
export function splitCitations(text: string): (string | number)[] {
  const parts: (string | number)[] = [];
  const re = /\[(\d{1,3})\]/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    parts.push(Number(m[1]));
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

export function CitedText({ text, citations }: { text: string; citations: Citation[] }) {
  const [open, setOpen] = useState<Citation | null>(null);
  const byId = new Map(citations.map((c) => [c.source_id, c]));
  return (
    <>
      <div className="whitespace-pre-wrap leading-relaxed">
        {splitCitations(text).map((part, i) => {
          if (typeof part === "string") return <Fragment key={i}>{part}</Fragment>;
          const c = byId.get(part);
          if (!c) return <Fragment key={i}>[{part}]</Fragment>;
          return (
            <button
              key={i}
              type="button"
              onClick={() => setOpen(c)}
              className="mx-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded bg-primary/10 px-1 align-baseline text-xs font-medium text-primary hover:bg-primary/20"
              aria-label={`Source ${part}: ${c.document_title}`}
            >
              {part}
            </button>
          );
        })}
      </div>
      {citations.length > 0 && <SourceList citations={citations} onOpen={setOpen} />}
      <Dialog open={!!open} onOpenChange={(o) => !o && setOpen(null)}>
        {open && (
          <DialogContent side="right" title={`[${open.source_id}] ${open.document_title}`}>
            <p className="text-sm text-muted-foreground">
              {open.page_number ? `Page ${open.page_number}` : null}
              {open.page_number && open.section_path ? " · " : null}
              {open.section_path}
            </p>
            <blockquote className="whitespace-pre-wrap rounded-md border-l-4 border-primary/40 bg-muted/50 p-3 text-sm">
              {open.snippet}
            </blockquote>
            <Link href={`/documents/${open.document_id}`} className="text-sm text-primary hover:underline">
              Open document →
            </Link>
          </DialogContent>
        )}
      </Dialog>
    </>
  );
}

function SourceList({ citations, onOpen }: { citations: Citation[]; onOpen: (c: Citation) => void }) {
  const unique = Array.from(new Map(citations.map((c) => [c.source_id, c])).values());
  return (
    <div className="mt-3 flex flex-wrap gap-1.5" aria-label="Sources">
      {unique.map((c) => (
        <button
          key={c.source_id}
          type="button"
          onClick={() => onOpen(c)}
          className="max-w-64 truncate rounded-full border px-2 py-0.5 text-xs text-muted-foreground hover:bg-accent"
        >
          [{c.source_id}] {c.document_title}
          {c.page_number ? ` p.${c.page_number}` : ""}
        </button>
      ))}
    </div>
  );
}
