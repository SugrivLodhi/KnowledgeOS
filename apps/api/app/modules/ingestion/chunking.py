"""Token-aware chunking strategies.

* ``heading``: never merges text across top-level sections; chunks carry their section path.
* ``recursive``: packs blocks up to the size limit regardless of section.
Both split oversized blocks recursively (paragraph → sentence → hard token split)
and add token overlap between consecutive chunks of the same section.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.core.tokens import count_tokens, truncate_to_tokens
from app.modules.ingestion.parsers import Block, ParsedDocument


@dataclass
class Chunk:
    index: int
    text: str
    token_count: int
    page_number: int | None
    section_path: str | None
    metadata: dict[str, Any] = field(default_factory=dict)


def normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    text = re.sub(r"[\u200b-\u200d\ufeff]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _split_oversized(text: str, size: int) -> list[str]:
    if count_tokens(text) <= size:
        return [text]
    for sep in ("\n\n", "\n", r"(?<=[.!?])\s+", " "):
        parts = (
            [p for p in re.split(sep, text) if p.strip()]
            if sep.startswith("(")
            else [p for p in text.split(sep) if p.strip()]
        )
        if len(parts) > 1:
            out: list[str] = []
            buf = ""
            joiner = " " if sep.startswith("(") else sep
            for p in parts:
                cand = f"{buf}{joiner}{p}" if buf else p
                if count_tokens(cand) <= size:
                    buf = cand
                else:
                    if buf:
                        out.append(buf)
                    if count_tokens(p) > size:
                        out.extend(_split_oversized(p, size))
                        buf = ""
                    else:
                        buf = p
            if buf:
                out.append(buf)
            return out
    # single giant token run: hard split
    pieces = []
    rest = text
    while rest:
        head = truncate_to_tokens(rest, size)
        if not head:
            break
        pieces.append(head)
        rest = rest[len(head) :]
    return pieces


def _tail(text: str, tokens: int) -> str:
    if tokens <= 0:
        return ""
    words = text.split()
    out: list[str] = []
    for w in reversed(words):
        out.insert(0, w)
        if count_tokens(" ".join(out)) >= tokens:
            break
    return " ".join(out)


def chunk_document(
    doc: ParsedDocument, *, strategy: str = "heading", chunk_size: int = 700, chunk_overlap: int = 100
) -> list[Chunk]:
    blocks = [
        Block(text=normalize_text(b.text), page=b.page, section_path=b.section_path, kind=b.kind) for b in doc.blocks
    ]
    blocks = [b for b in blocks if b.text]

    def group_key(b: Block) -> tuple[str, ...]:
        return tuple(b.section_path[:2]) if strategy == "heading" else ()

    chunks: list[Chunk] = []
    buf: list[Block] = []
    buf_tokens = 0
    prev_text_in_group = ""

    def flush() -> None:
        nonlocal buf, buf_tokens, prev_text_in_group
        if not buf:
            return
        body = "\n\n".join(b.text for b in buf)
        section = " > ".join(buf[-1].section_path) if buf[-1].section_path else None
        overlap_text = _tail(prev_text_in_group, chunk_overlap) if prev_text_in_group else ""
        text = f"{overlap_text}\n\n{body}".strip() if overlap_text else body
        pages = [b.page for b in buf if b.page is not None]
        chunks.append(
            Chunk(
                index=len(chunks),
                text=text,
                token_count=count_tokens(text),
                page_number=pages[0] if pages else None,
                section_path=section,
                metadata={"page_end": pages[-1]} if pages and pages[-1] != pages[0] else {},
            )
        )
        prev_text_in_group = body
        buf, buf_tokens = [], 0

    current_group: tuple[str, ...] | None = None
    for block in blocks:
        g = group_key(block)
        if current_group is not None and g != current_group:
            flush()
            prev_text_in_group = ""
        current_group = g
        for piece in _split_oversized(
            block.text, chunk_size - chunk_overlap if chunk_size > chunk_overlap else chunk_size
        ):
            t = count_tokens(piece)
            if buf and buf_tokens + t > chunk_size - chunk_overlap:
                flush()
            buf.append(Block(text=piece, page=block.page, section_path=block.section_path, kind=block.kind))
            buf_tokens += t
    flush()
    return chunks
