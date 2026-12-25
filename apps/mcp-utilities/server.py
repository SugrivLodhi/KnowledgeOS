"""KnowledgeOS example MCP server: safe, side-effect-free utilities.

Tools: current_time, convert_units, calculate (AST-restricted arithmetic, no eval).
Transport: Streamable HTTP at /mcp. Requires `Authorization: Bearer <MCP_AUTH_TOKEN>`.
"""

from __future__ import annotations

import ast
import operator
import os
import secrets
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mcp.server.mcpserver import MCPServer
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

mcp = MCPServer(name="knowledgeos-utilities", instructions="Safe utility tools: time, unit conversion, arithmetic.")

_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

_UNITS = {
    # length (meters)
    "mm": ("length", 0.001),
    "cm": ("length", 0.01),
    "m": ("length", 1.0),
    "km": ("length", 1000.0),
    "in": ("length", 0.0254),
    "ft": ("length", 0.3048),
    "mi": ("length", 1609.344),
    # mass (kilograms)
    "g": ("mass", 0.001),
    "kg": ("mass", 1.0),
    "lb": ("mass", 0.45359237),
    "oz": ("mass", 0.028349523125),
    # data (bytes)
    "b": ("data", 1.0),
    "kb": ("data", 1e3),
    "mb": ("data", 1e6),
    "gb": ("data", 1e9),
    "tb": ("data", 1e12),
}


def _eval(node: ast.AST, depth: int = 0) -> float:
    if depth > 50:
        raise ValueError("Expression too deep")
    if isinstance(node, ast.Expression):
        return _eval(node.body, depth + 1)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _eval(node.left, depth + 1), _eval(node.right, depth + 1)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("Exponent too large")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand, depth + 1))
    raise ValueError("Only numbers and + - * / // % ** are allowed")


@mcp.tool(description="Return the current date and time in an IANA timezone (default UTC).")
def current_time(timezone: str = "UTC") -> str:
    try:
        tz = ZoneInfo(timezone)
    except ZoneInfoNotFoundError:
        return f"Unknown timezone '{timezone}'"
    return datetime.now(UTC).astimezone(tz).isoformat(timespec="seconds")


@mcp.tool(
    description="Convert a value between units of the same kind (length: mm cm m km in ft mi; mass: g kg lb oz; data: b kb mb gb tb; temperature: c f k)."
)
def convert_units(value: float, from_unit: str, to_unit: str) -> str:
    f, t = from_unit.lower(), to_unit.lower()
    temps = {"c", "f", "k"}
    if f in temps and t in temps:
        c = value if f == "c" else (value - 32) * 5 / 9 if f == "f" else value - 273.15
        out = c if t == "c" else c * 9 / 5 + 32 if t == "f" else c + 273.15
        return f"{value} {from_unit} = {round(out, 6)} {to_unit}"
    if f not in _UNITS or t not in _UNITS:
        return "Unsupported unit"
    (kf, ff), (kt, ft) = _UNITS[f], _UNITS[t]
    if kf != kt:
        return f"Cannot convert {kf} to {kt}"
    return f"{value} {from_unit} = {round(value * ff / ft, 6)} {to_unit}"


@mcp.tool(description="Safely evaluate an arithmetic expression, e.g. '(12.5 * 4) / 3'.")
def calculate(expression: str) -> str:
    if len(expression) > 200:
        return "Expression too long"
    try:
        result = _eval(ast.parse(expression, mode="eval"))
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError) as e:
        return f"Error: {e}"
    return str(round(result, 10))


class BearerAuth:
    """Minimal static-token auth so the server is never exposed unauthenticated."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app, self.token = app, token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path", "") != "/healthz":
            headers = dict(scope.get("headers") or [])
            auth = headers.get(b"authorization", b"").decode()
            if not (auth.startswith("Bearer ") and secrets.compare_digest(auth[7:], self.token)):
                await JSONResponse({"error": "unauthorized"}, status_code=401)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def create_app(token: str | None = None) -> ASGIApp:
    from mcp.server.transport_security import TransportSecuritySettings

    inner = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        host="0.0.0.0",  # noqa: S104
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    return BearerAuth(inner, token or os.environ.get("MCP_AUTH_TOKEN", "dev-mcp-token"))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8765")))  # noqa: S104
