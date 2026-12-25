from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core.jobs import drain_inline_jobs
from tests.helpers import create_kb

DATASETS = Path(__file__).resolve().parents[1] / "evals" / "datasets"


def load_eval() -> dict[str, Any]:
    return json.loads((DATASETS / "retrieval_eval.json").read_text(encoding="utf-8"))


async def ingest_corpus(acc: Any, name: str = "Corpus") -> str:
    kb = await create_kb(acc, name=name, chunk_size=250, chunk_overlap=30)
    for f in sorted((DATASETS / "corpus").iterdir()):
        r = await acc.post(f"/api/v1/knowledge-bases/{kb}/documents", files={"file": (f.name, f.read_bytes())})
        assert r.status_code == 201, r.text
    await drain_inline_jobs()
    return kb
