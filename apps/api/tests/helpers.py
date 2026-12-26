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


async def pay_for_plan(acc: Any, plan: str, cycle: str = "monthly", method: str = "card") -> str:
    """Full simulated Razorpay checkout (order → pay → verify signature); returns the invoice id."""
    from app.core.jobs import drain_inline_jobs

    order = await acc.post("/api/v1/billing/checkout", json={"plan_code": plan, "billing_cycle": cycle})
    assert order.status_code == 200, order.text
    paid = await acc.post(
        "/api/v1/billing/mock-razorpay/pay",
        json={"razorpay_order_id": order.json()["gateway_order_id"], "method": method, "outcome": "success"},
    )
    assert paid.status_code == 200, paid.text
    verified = await acc.post("/api/v1/billing/checkout/verify", json=paid.json())
    assert verified.status_code == 200, verified.text
    await drain_inline_jobs()
    invoices = (await acc.get("/api/v1/billing/invoices")).json()["items"]
    return str(invoices[0]["id"])
