"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";

/**
 * Cursor pagination state for keyset-paged API lists (`{ items, next_cursor }`).
 * Keeps the stack of cursors visited so "previous" works without a backwards cursor.
 */
export function useCursorPages() {
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  return {
    cursor: cursors[cursors.length - 1],
    page: cursors.length,
    hasPrevious: cursors.length > 1,
    previous: () => setCursors((c) => (c.length > 1 ? c.slice(0, -1) : c)),
    next: (cursor: string) => setCursors((c) => [...c, cursor]),
    reset: () => setCursors([null]),
  };
}

export function Pager({
  pages,
  nextCursor,
  previousLabel = "Previous",
  nextLabel = "Next",
  className = "flex justify-end gap-2",
}: {
  pages: ReturnType<typeof useCursorPages>;
  nextCursor: string | null | undefined;
  previousLabel?: string;
  nextLabel?: string;
  className?: string;
}) {
  if (!pages.hasPrevious && !nextCursor) return null;
  return (
    <nav aria-label="Pagination" className={className}>
      <Button variant="outline" size="sm" disabled={!pages.hasPrevious} onClick={pages.previous}>
        {previousLabel}
      </Button>
      <span className="self-center text-xs text-muted-foreground" aria-live="polite">
        Page {pages.page}
      </span>
      <Button
        variant="outline"
        size="sm"
        disabled={!nextCursor}
        onClick={() => nextCursor && pages.next(nextCursor)}
      >
        {nextLabel}
      </Button>
    </nav>
  );
}
