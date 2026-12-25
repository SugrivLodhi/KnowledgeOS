"""Pluggable document parsers producing a common representation.

Every format is converted to a ``ParsedDocument``: an ordered list of text
``Block``s, each carrying its page number (if any) and heading path, so page and
section references survive chunking. Add a format by registering a parser.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from app.modules.knowledge.validation import decode_text


@dataclass
class Block:
    text: str
    page: int | None = None
    section_path: list[str] = field(default_factory=list)
    kind: str = "paragraph"  # paragraph | heading | table | list | code


@dataclass
class ParsedDocument:
    blocks: list[Block]
    page_count: int | None = None
    metadata: dict[str, object] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n\n".join(b.text for b in self.blocks)


class ParseError(Exception):
    pass


Parser = Callable[[bytes], ParsedDocument]
PARSERS: dict[str, Parser] = {}


def parser(*mime_types: str) -> Callable[[Parser], Parser]:
    def deco(fn: Parser) -> Parser:
        for m in mime_types:
            PARSERS[m] = fn
        return fn

    return deco


def parse(data: bytes, mime_type: str) -> ParsedDocument:
    fn = PARSERS.get(mime_type)
    if fn is None:
        raise ParseError(f"No parser registered for {mime_type}")
    try:
        doc = fn(data)
    except ParseError:
        raise
    except Exception as e:
        raise ParseError(f"Failed to parse {mime_type}: {type(e).__name__}: {e}") from e
    doc.blocks = [b for b in doc.blocks if b.text.strip()]
    if not doc.blocks:
        raise ParseError("Document contains no extractable text (scanned PDFs need OCR, which is not enabled)")
    return doc


# ---------------------------------------------------------------- plain text
@parser("text/plain")
def parse_text(data: bytes) -> ParsedDocument:
    text = decode_text(data)
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    return ParsedDocument(blocks=[Block(text=p) for p in paras])


# ---------------------------------------------------------------- markdown
@parser("text/markdown")
def parse_markdown(data: bytes) -> ParsedDocument:
    text = decode_text(data)
    tokens = MarkdownIt("commonmark").enable("table").parse(text)
    lines = text.splitlines()
    blocks: list[Block] = []
    path: list[tuple[int, str]] = []
    covered = 0
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t.type == "heading_open":
            level = int(t.tag[1])
            title = tokens[i + 1].content.strip()
            path = [p for p in path if p[0] < level] + [(level, title)]
            blocks.append(Block(text=title, section_path=[p[1] for p in path], kind="heading"))
            covered = t.map[1] if t.map else covered
            i += 3
            continue
        if (t.map and t.level == 0 and t.type.endswith("_open")) or t.type in (
            "fence",
            "code_block",
            "html_block",
            "hr",
        ):
            if t.map and t.map[0] >= covered:
                start, end = t.map
                chunk = "\n".join(lines[start:end]).strip()
                kind = {
                    "table_open": "table",
                    "fence": "code",
                    "code_block": "code",
                    "bullet_list_open": "list",
                    "ordered_list_open": "list",
                }.get(t.type, "paragraph")
                if chunk:
                    blocks.append(Block(text=chunk, section_path=[p[1] for p in path], kind=kind))
                covered = end
        i += 1
    return ParsedDocument(blocks=blocks)


# ---------------------------------------------------------------- html
@parser("text/html")
def parse_html(data: bytes) -> ParsedDocument:
    soup = BeautifulSoup(decode_text(data), "html.parser")
    for tag in soup(["script", "style", "noscript", "iframe", "svg", "nav", "footer", "form"]):
        tag.decompose()
    title = soup.title.get_text(strip=True) if soup.title else None
    body = soup.body or soup
    blocks: list[Block] = []
    path: list[tuple[int, str]] = []
    for el in body.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "pre", "table", "blockquote"]):
        if el.find_parent(["table", "pre"]) and el.name not in ("table", "pre"):
            continue
        if el.name == "li" and el.find_parent("li"):
            continue
        if el.name.startswith("h"):
            level = int(el.name[1])
            text = el.get_text(" ", strip=True)
            path = [p for p in path if p[0] < level] + [(level, text)]
            blocks.append(Block(text=text, section_path=[p[1] for p in path], kind="heading"))
        elif el.name == "table":
            rows = [
                " | ".join(c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])) for tr in el.find_all("tr")
            ]
            blocks.append(
                Block(text="\n".join(r for r in rows if r.strip()), section_path=[p[1] for p in path], kind="table")
            )
        else:
            text = el.get_text(" ", strip=True) if el.name != "pre" else el.get_text()
            if el.name == "li":
                text = f"- {text}"
            blocks.append(
                Block(text=text, section_path=[p[1] for p in path], kind="code" if el.name == "pre" else "paragraph")
            )
    if not blocks:
        text = body.get_text("\n", strip=True)
        blocks = [Block(text=p) for p in text.split("\n\n") if p.strip()]
    return ParsedDocument(blocks=blocks, metadata={"title": title} if title else {})


# ---------------------------------------------------------------- csv
@parser("text/csv")
def parse_csv(data: bytes) -> ParsedDocument:
    """Each row becomes a self-describing 'header: value' record so chunks stay meaningful."""
    text = decode_text(data)
    try:
        dialect = csv.Sniffer().sniff(text[:4096])
    except csv.Error:
        dialect = csv.excel  # type: ignore[assignment]
    reader = csv.reader(io.StringIO(text), dialect)
    rows = [r for r in reader if any(c.strip() for c in r)]
    if not rows:
        return ParsedDocument(blocks=[])
    header = [h.strip() or f"column_{i + 1}" for i, h in enumerate(rows[0])]
    blocks = []
    for n, row in enumerate(rows[1:], start=2):
        pairs = [
            f"{header[i] if i < len(header) else f'column_{i + 1}'}: {v.strip()}"
            for i, v in enumerate(row)
            if v.strip()
        ]
        blocks.append(Block(text=f"Row {n}: " + "; ".join(pairs), kind="table"))
    return ParsedDocument(blocks=blocks, metadata={"columns": header, "rows": len(rows) - 1})


# ---------------------------------------------------------------- json
@parser("application/json")
def parse_json(data: bytes) -> ParsedDocument:
    obj = json.loads(decode_text(data))
    blocks: list[Block] = []

    def walk(node: object, path: list[str]) -> None:
        if isinstance(node, dict):
            scalars = {k: v for k, v in node.items() if not isinstance(v, (dict, list))}
            if scalars:
                blocks.append(Block(text="; ".join(f"{k}: {v}" for k, v in scalars.items()), section_path=path))
            for k, v in node.items():
                if isinstance(v, (dict, list)):
                    walk(v, [*path, str(k)])
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, [*path, f"[{i}]"])
        else:
            blocks.append(Block(text=str(node), section_path=path))

    walk(obj, [])
    return ParsedDocument(blocks=blocks)


# ---------------------------------------------------------------- pdf
@parser("application/pdf")
def parse_pdf(data: bytes) -> ParsedDocument:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception as e:
            raise ParseError("Encrypted PDFs are not supported") from e
    blocks: list[Block] = []
    for page_no, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        for para in re.split(r"\n\s*\n", text):
            para = re.sub(r"[ \t]+", " ", para).strip()
            if para:
                blocks.append(Block(text=para, page=page_no))
    meta: dict[str, object] = {}
    if reader.metadata and reader.metadata.title:
        meta["title"] = str(reader.metadata.title)
    return ParsedDocument(blocks=blocks, page_count=len(reader.pages), metadata=meta)


# ---------------------------------------------------------------- docx
@parser("application/vnd.openxmlformats-officedocument.wordprocessingml.document")
def parse_docx(data: bytes) -> ParsedDocument:
    import docx

    d = docx.Document(io.BytesIO(data))
    blocks: list[Block] = []
    path: list[tuple[int, str]] = []
    for p in d.paragraphs:
        text = p.text.strip()
        if not text:
            continue
        style = (p.style.name or "").lower() if p.style is not None else ""
        m = re.match(r"heading (\d)", style)
        if m or style == "title":
            level = int(m.group(1)) if m else 0
            path = [x for x in path if x[0] < level] + [(level, text)]
            blocks.append(Block(text=text, section_path=[x[1] for x in path], kind="heading"))
        else:
            kind = "list" if "list" in style else "paragraph"
            blocks.append(Block(text=text, section_path=[x[1] for x in path], kind=kind))
    for table in d.tables:
        rows = [" | ".join(c.text.strip() for c in row.cells) for row in table.rows]
        blocks.append(Block(text="\n".join(rows), section_path=[x[1] for x in path], kind="table"))
    return ParsedDocument(blocks=blocks)
