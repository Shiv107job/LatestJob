"""SSRF guard for outbound URL fetches.

Several endpoints issue HTTP requests to URLs that originate from job data
(connector-scraped apply URLs, employer career pages). A compromised or
malicious source could inject an internal URL (e.g. ``http://169.254.169.254/``
cloud metadata, ``http://localhost:8000/admin``, ``http://10.0.0.1/``) and
abuse the server as an SSRF proxy. This module validates a URL before any
outbound request is made.

Rules:
  - scheme must be ``http`` or ``https`` (no ``file://``, ``gopher://``, ``ftp://``…)
  - host must resolve to a PUBLIC address only:
        * reject loopback (127.0.0.0/8, ::1)
        * reject private / RFC1918 (10/8, 172.16/12, 192.168/16)
        * reject link-local (169.254/16) — blocks AWS/GCP/Azure metadata
        * reject CGNAT (100.64/10), uniquelocal (fc00::/7), multicast, reserved
  - the resolved IP is checked, not just the hostname, so DNS-rebinding and
    DNS-names-that-resolve-to-internal-IPs are blocked too.

Used by the jobs verify endpoint and by recovery link-checking.
"""
from __future__ import annotations
import ipaddress
import socket
from urllib.parse import urlparse

ALLOWED_SCHEMES = {"http", "https"}


class UnsafeUrlError(ValueError):
    """Raised when a URL is refused by the SSRF guard."""


def _is_safe_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    # Reject everything that is not a global unicast address reachable on the
    # public internet. ip_address.is_global is True only for public addresses;
    # it is False for loopback, private, link-local, multicast, reserved, etc.
    if not addr.is_global:
        return False
    # Defence in depth: is_global already covers the above, but be explicit.
    if addr.is_loopback or addr.is_private or addr.is_link_local or addr.is_multicast or addr.is_reserved or addr.is_unspecified:
        return False
    return True


def validate_url(url: str | None) -> str:
    """Validate ``url`` for safe outbound fetching. Returns the cleaned URL or
    raises ``UnsafeUrlError``. ``None``/empty → raises (callers should check first)."""
    if not url or not isinstance(url, str):
        raise UnsafeUrlError("missing URL")
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise UnsafeUrlError(f"scheme '{parsed.scheme}' not allowed")
    host = parsed.hostname
    if not host:
        raise UnsafeUrlError("no host in URL")
    # If the host is already a literal IP, check it directly.
    try:
        ipaddress.ip_address(host)
        if not _is_safe_ip(host):
            raise UnsafeUrlError(f"host IP {host} is not a public address")
        return url
    except ValueError:
        pass  # not a literal IP — resolve below
    # Resolve every A/AAAA record; ALL must be public. If any resolves to an
    # internal address, refuse (blocks DNS-rebinding to internals).
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as e:
        raise UnsafeUrlError(f"cannot resolve host {host}: {e}") from e
    if not infos:
        raise UnsafeUrlError(f"no addresses for host {host}")
    for family, _stype, _proto, _canon, sockaddr in infos:
        ip = sockaddr[0]
        # IPv6 sockaddr may include scope; strip it
        if "%" in ip:
            ip = ip.split("%", 1)[0]
        if not _is_safe_ip(ip):
            raise UnsafeUrlError(f"{host} resolves to non-public address {ip}")
    return url
