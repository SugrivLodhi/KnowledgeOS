"""SSRF protection for any server-side outbound request (URL import, MCP, http tool)."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from app.core.config import get_settings
from app.core.errors import ValidationFailedError


def _is_private(ip: str) -> bool:
    """True for anything that is not a globally routable unicast address.

    ``is_global`` also excludes ranges ``is_private`` misses, such as CGNAT 100.64.0.0/10.
    IPv4-mapped IPv6 addresses are checked as their IPv4 form."""
    addr = ipaddress.ip_address(ip)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return any(
        [
            not addr.is_global,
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
