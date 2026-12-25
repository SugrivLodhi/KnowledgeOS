"""SSRF guard: only globally routable http(s) destinations unless explicitly allow-listed."""

from __future__ import annotations

import socket

import pytest

from app.core.errors import ValidationFailedError
from app.core.ssrf import _is_private, validate_outbound_url


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.1.2.3",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.1.1",
        "0.0.0.0",
        "224.0.0.1",
        "240.0.0.1",
        "::1",
        "fd00::1",
        "fe80::1",
        "::ffff:10.0.0.1",
        "::ffff:169.254.169.254",
        "192.0.0.8",
        "198.18.0.1",
    ],
)
def test_non_global_addresses_are_blocked(ip):
    assert _is_private(ip)


@pytest.mark.parametrize("ip", ["8.8.8.8", "1.1.1.1", "2606:4700:4700::1111", "93.184.215.14"])
def test_public_addresses_are_allowed(ip):
    assert not _is_private(ip)


def _resolve_to(monkeypatch, ip: str) -> None:
    fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(fam, socket.SOCK_STREAM, 6, "", (ip, 443))])


@pytest.mark.parametrize("url", ["file:///etc/passwd", "gopher://x/", "ftp://example.com/a", "javascript:alert(1)"])
def test_non_http_schemes_rejected(url):
    with pytest.raises(ValidationFailedError):
        validate_outbound_url(url)


def test_dns_rebinding_to_metadata_is_rejected(monkeypatch):
    _resolve_to(monkeypatch, "169.254.169.254")
    with pytest.raises(ValidationFailedError):
        validate_outbound_url("https://innocent.example.com/latest/meta-data")


def test_cgnat_destination_rejected(monkeypatch):
    _resolve_to(monkeypatch, "100.64.0.10")
    with pytest.raises(ValidationFailedError):
        validate_outbound_url("https://carrier.example.com/")


def test_allow_listed_internal_host_passes(monkeypatch):
    _resolve_to(monkeypatch, "172.18.0.5")
    assert validate_outbound_url("http://mcp-utilities:8765/mcp", extra_allowed_hosts=["mcp-utilities"])


def test_public_destination_passes(monkeypatch):
    _resolve_to(monkeypatch, "93.184.215.14")
    assert validate_outbound_url("https://example.com/path?q=1")
