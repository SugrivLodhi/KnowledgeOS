import pytest

from app.core.errors import PayloadTooLargeError, ValidationFailedError
from app.modules.ingestion.chunking import chunk_document, normalize_text
from app.modules.ingestion.parsers import ParseError, parse
from app.modules.knowledge.validation import sanitize_filename, validate_upload
from tests.fixtures.builders import make_docx, make_pdf

MD = b"""# Handbook

Intro paragraph.

## Leave Policy

Employees get 20 days of paid leave per year.

- item one
- item two

## Expenses

| Item | Limit |
|------|-------|
| Meals | 50 |
"""


def test_markdown_sections():
    doc = parse(MD, "text/markdown")
    leave = [b for b in doc.blocks if "20 days" in b.text][0]
    assert leave.section_path == ["Handbook", "Leave Policy"]
    assert any(b.kind == "table" for b in doc.blocks)
    assert any(b.kind == "list" for b in doc.blocks)


def test_pdf_pages():
    data = make_pdf(["Page one talks about onboarding.", "Page two covers security training."])
    doc = parse(data, "application/pdf")
    assert doc.page_count == 2
    assert [b.page for b in doc.blocks if "security" in b.text] == [2]


def test_docx_headings_and_tables():
    data = make_docx([("Benefits", ["Dental coverage is included."])], table=[["Plan", "Cost"], ["Basic", "0"]])
    doc = parse(data, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    dental = [b for b in doc.blocks if "Dental" in b.text][0]
    assert dental.section_path == ["Benefits"]
    assert any(b.kind == "table" and "Basic" in b.text for b in doc.blocks)


def test_html_strips_scripts_and_keeps_headings():
    html = b"<html><head><title>T</title><script>alert(1)</script></head><body><h1>Guide</h1><p>Hello world.</p></body></html>"
    doc = parse(html, "text/html")
    assert "alert" not in doc.text
    assert doc.blocks[-1].section_path == ["Guide"]
    assert doc.metadata["title"] == "T"


def test_csv_rows_are_self_describing():
    doc = parse(b"name,city\nAda,London\nAlan,Wilmslow\n", "text/csv")
    assert doc.blocks[0].text == "Row 2: name: Ada; city: London"


def test_json_flatten():
    doc = parse(b'{"product": {"name": "Widget", "price": 3}}', "application/json")
    assert doc.blocks[0].text == "name: Widget; price: 3"
    assert doc.blocks[0].section_path == ["product"]


def test_empty_text_raises():
    with pytest.raises(ParseError):
        parse(b"   \n\n  ", "text/plain")


def test_chunking_respects_size_overlap_and_sections():
    doc = parse(MD + b"\n\n## Long\n\n" + (b"Sentence about compliance rules. " * 300), "text/markdown")
    chunks = chunk_document(doc, strategy="heading", chunk_size=200, chunk_overlap=40)
    assert all(c.token_count <= 260 for c in chunks)
    assert [c.index for c in chunks] == list(range(len(chunks)))
    leave = [c for c in chunks if "20 days" in c.text][0]
    assert leave.section_path == "Handbook > Leave Policy"
    # expenses never merged with leave policy under heading strategy
    assert "Meals" not in leave.text
    long_chunks = [c for c in chunks if c.section_path and c.section_path.endswith("Long")]
    assert len(long_chunks) > 3


def test_recursive_strategy_packs_across_sections():
    doc = parse(MD, "text/markdown")
    chunks = chunk_document(doc, strategy="recursive", chunk_size=500, chunk_overlap=50)
    assert len(chunks) == 1


def test_normalize():
    assert normalize_text("a\u00a0b\r\n\r\n\r\n\r\nc\u200b") == "a b\n\nc"


def test_upload_validation():
    assert validate_upload("../../etc/passwd.txt", b"hello").filename == "passwd.txt"
    with pytest.raises(ValidationFailedError):
        validate_upload("x.exe", b"MZ")
    with pytest.raises(ValidationFailedError):
        validate_upload("fake.pdf", b"not a pdf")
    with pytest.raises(ValidationFailedError):
        validate_upload("fake.docx", b"PK\x03\x04garbage")
    with pytest.raises(ValidationFailedError):
        validate_upload("bin.txt", b"\x00\x01\x02")
    with pytest.raises(ValidationFailedError):
        validate_upload("bad.json", b"{not json")
    with pytest.raises(ValidationFailedError):
        validate_upload("empty.md", b"")
    assert validate_upload("ok.pdf", make_pdf(["x"])).mime_type == "application/pdf"
    assert sanitize_filename("a<b>c?.md") == "a_b_c_.md"


def test_upload_size_limit(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "max_upload_mb", 0)
    with pytest.raises(PayloadTooLargeError):
        validate_upload("a.txt", b"x")
