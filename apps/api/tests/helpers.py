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


def parse_sse(text: str) -> list[tuple[str, Any]]:
    import json

    events: list[tuple[str, Any]] = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        name, data = None, []
        for line in block.split("\n"):
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].strip())
        if name and data:
            events.append((name, json.loads("\n".join(data))))
    return events


async def create_assistant(acc: Any, **body: Any) -> dict[str, Any]:
    body.setdefault("name", "Helper")
    r = await acc.post(f"/api/v1/workspaces/{acc.workspace_id}/assistants", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def chat(acc: Any, conversation_id: str, content: str) -> list[tuple[str, Any]]:
    r = await acc.post(f"/api/v1/conversations/{conversation_id}/messages", json={"content": content})
    assert r.status_code == 200, r.text
    return parse_sse(r.text)


async def new_conversation(acc: Any, assistant_id: str) -> str:
    r = await acc.post(f"/api/v1/assistants/{assistant_id}/conversations", json={})
    assert r.status_code == 201, r.text
    return r.json()["id"]
