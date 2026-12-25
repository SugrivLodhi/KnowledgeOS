from __future__ import annotations

from typing import Any

from app.core.jobs import drain_inline_jobs


async def create_kb(acc: Any, name: str = "KB", **cfg: Any) -> str:
    body: dict[str, Any] = {"name": name}
    if cfg:
        body["chunking_config"] = cfg
    r = await acc.post(f"/api/v1/workspaces/{acc.workspace_id}/knowledge-bases", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def upload(acc: Any, kb_id: str, filename: str, data: bytes, *, drain: bool = True, **form: Any) -> Any:
    r = await acc.post(f"/api/v1/knowledge-bases/{kb_id}/documents", files={"file": (filename, data)}, data=form)
    if drain:
        await drain_inline_jobs()
    return r
