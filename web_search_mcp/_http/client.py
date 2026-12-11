"""Shared httpx client instances and JSON API client factory."""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from urllib.parse import urlparse

import httpx

from .._config import settings

_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_6TO4_RELAY_NETWORK = ipaddress.ip_network("192.88.99.0/24")


def _is_blocked_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True if *addr* falls in a non-public/internal range."""
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
        or addr in _CGNAT_NETWORK
        or addr in _6TO4_RELAY_NETWORK
    )


def _default_resolver(host: str) -> list[str]:
    """Resolve *host* to all its IP address strings."""
    infos = socket.getaddrinfo(host, None)
    resolved: list[str] = []
    for info in infos:
        ip = str(info[4][0])
        if ip not in resolved:
            resolved.append(ip)
    return resolved


def validate_url(url: str, *, resolver: Callable[[str], list[str]] | None = None) -> str:
    """Validate URL has a supported scheme and does not target a private/internal address.

    Blocks:
    - Unsupported schemes (non-http/https)
    - Literal IPs in non-public ranges: loopback (127/8, ::1), private (10/8,
      172.16/12, 192.168/16, fd00::/8), link-local (169.254/16, fe80::/10),
      carrier-grade NAT (100.64.0.0/10), multicast (224.0.0.0/4),
      6to4 relay (192.88.99.0/24), and reserved (240.0.0.0/4, ::2)
    - Hostnames that resolve to any of the above ranges. Resolution is
      fail-closed: a hostname that cannot be resolved is rejected.

    Args:
        url: The URL to validate.
        resolver: Optional hostname -> list of IP address strings. Defaults to
            system DNS. Inject a stub in tests to stay offline.

    Returns:
        The validated URL, unchanged.

    Raises:
        ValueError: If the scheme is unsupported, the hostname is missing,
            resolution fails, or any candidate address is blocked.
    """
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        msg = f"Unsupported URL scheme: {parsed.scheme!r}"
        raise ValueError(msg)

    host = (parsed.hostname or "").strip()
    if not host:
        msg = "URL has no hostname"
        raise ValueError(msg)

    resolve = _default_resolver if resolver is None else resolver

    try:
        addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = [
            ipaddress.ip_address(host)
        ]
    except ValueError:
        # Hostname: resolve it, failing closed on any resolution error.
        try:
            resolved = resolve(host)
        except OSError as e:
            msg = f"Could not resolve hostname: {host!r}"
            raise ValueError(msg) from e
        addresses = [ipaddress.ip_address(ip) for ip in resolved]

    for addr in addresses:
        if _is_blocked_ip(addr):
            msg = f"URL resolves to a blocked address range: {addr}"
            raise ValueError(msg)

    return url


http_client = httpx.Client(
    timeout=30.0,
    headers={"User-Agent": settings.user_agent},
    follow_redirects=False,
    verify=True,
)


def get_json_client(timeout: float = 15.0) -> httpx.Client:
    """Return a context-managed httpx client configured for JSON API calls."""
    return httpx.Client(
        timeout=timeout,
        headers={
            "User-Agent": settings.user_agent,
            "Accept": "application/json",
        },
        verify=True,
    )
