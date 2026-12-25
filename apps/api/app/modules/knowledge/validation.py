"""Upload validation: extension allowlist, size limit, magic-byte/content sniffing,
zip-bomb guard and filename sanitisation. Uploaded content is always untrusted."""

from __future__ import annotations

import io
import json
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath

from app.core.config import get_settings
from app.core.errors import PayloadTooLargeError, ValidationFailedError

MIME_BY_EXT = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".csv": "text/csv",
    ".html": "text/html",
    ".htm": "text/html",
    ".json": "application/json",
}
TEXT_EXTS = {".txt", ".md", ".markdown", ".csv", ".html", ".htm", ".json"}
MAX_DOCX_UNCOMPRESSED = 200 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100


@dataclass(frozen=True)
class ValidatedFile:
    filename: str
    extension: str
    mime_type: str
    data: bytes


def sanitize_filename(name: str) -> str:
    name = unicodedata.normalize("NFKC", name or "")
    name = PurePosixPath(name.replace("\\", "/")).name
    name = re.sub(r"[^\w.\- ()]+", "_", name).strip(" .")
    return (name or "file")[:200]


def decode_text(data: bytes) -> str:
    if b"\x00" in data[:8192]:
        raise ValidationFailedError("File appears to be binary, not text", code="invalid_content")
    for enc in ("utf-8-sig", "utf-16"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    try:
        return data.decode("cp1252")
    except UnicodeDecodeError as e:
        raise ValidationFailedError("Unsupported text encoding", code="invalid_content") from e


def _check_docx(data: bytes) -> None:
    if not data.startswith(b"PK\x03\x04"):
        raise ValidationFailedError("File content is not a valid DOCX (zip) document", code="invalid_content")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise ValidationFailedError("ZIP archive is not a Word document", code="invalid_content")
            total = sum(i.file_size for i in zf.infolist())
            if total > MAX_DOCX_UNCOMPRESSED or total > max(len(data), 1) * MAX_COMPRESSION_RATIO:
                raise ValidationFailedError("Archive expands too much (possible zip bomb)", code="invalid_content")
    except zipfile.BadZipFile as e:
        raise ValidationFailedError("Corrupt DOCX archive", code="invalid_content") from e


def validate_upload(filename: str, data: bytes) -> ValidatedFile:
    s = get_settings()
    clean = sanitize_filename(filename)
    ext = PurePosixPath(clean.lower()).suffix
    if ext not in s.allowed_extensions or ext not in MIME_BY_EXT:
        raise ValidationFailedError(
            f"Unsupported file type '{ext or 'none'}'. Allowed: {', '.join(sorted(s.allowed_extensions))}",
            code="unsupported_file_type",
        )
    if len(data) == 0:
        raise ValidationFailedError("File is empty", code="empty_file")
    if len(data) > s.max_upload_bytes:
        raise PayloadTooLargeError(f"File exceeds the {s.max_upload_mb} MB limit")

    if ext == ".pdf":
        if not data.lstrip()[:5] == b"%PDF-":
            raise ValidationFailedError("File content is not a valid PDF", code="invalid_content")
    elif ext == ".docx":
        _check_docx(data)
    elif ext in TEXT_EXTS:
        text = decode_text(data)
        if ext == ".json":
            try:
                json.loads(text)
            except json.JSONDecodeError as e:
                raise ValidationFailedError("Invalid JSON content", code="invalid_content") from e
            except RecursionError as e:
                raise ValidationFailedError("JSON is nested too deeply", code="invalid_content") from e
        if data[:4] in (b"%PDF", b"PK\x03\x04"):
            raise ValidationFailedError("Binary content does not match text extension", code="invalid_content")
    return ValidatedFile(filename=clean, extension=ext, mime_type=MIME_BY_EXT[ext], data=data)
