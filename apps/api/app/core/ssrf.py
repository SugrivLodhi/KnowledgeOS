"""SSRF protection for any server-side outbound request (URL import, MCP, http tool)."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from app.core.config import get_settings
from app.core.errors import ValidationFailedError


def _is_private(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    return any(
        [
            addr.is_private,
            addr.is_loopback,
            addr.is_link_local,
            addr.is_multicast,
            addr.is_reserved,
            addr.is_unspecified,
        ]
    )


def validate_outbound_url(url: str, *, extra_allowed_hosts: list[str] | None = None) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValidationFailedError("Only http(s) URLs are allowed")
    host = parsed.hostname
    if not host:
        raise ValidationFailedError("URL has no host")
    allowed = set(get_settings().mcp_allowed_hosts) | set(extra_allowed_hosts or [])
    if host in allowed:
        return url
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as e:
        raise ValidationFailedError(f"Cannot resolve host '{host}'") from e
    for info in infos:
        if _is_private(str(info[4][0])):
            raise ValidationFailedError(f"Host '{host}' resolves to a private or reserved address")
    return url
