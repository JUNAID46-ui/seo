"""SSRF guard for crawl targets.

Before the crawler fetches a user-supplied target, the target's
hostname is resolved with socket.getaddrinfo AT CHECK TIME and the
crawl is refused when ANY resolved address is in a blocked network:
loopback, private (RFC 1918 plus IPv6 unique-local), link-local
(169.254.0.0/16, which includes the cloud metadata address
169.254.169.254), unspecified (0.0.0.0 / ::), or CGNAT shared address
space (100.64.0.0/10). Checking every resolved address matters: a
hostname that resolves to both a public and a private address is
still refused.

The blocked set is an explicit network list, deliberately NOT
ipaddress.is_private: is_private is a superset that also covers the
benchmarking range 198.18.0.0/15 and the documentation ranges
(192.0.2.0/24, 2001:db8::/32), and sandboxed resolvers map ordinary
public hostnames into 198.18.0.0/15, so is_private would refuse every
public target there. The explicit list matches the spec exactly.

Env override, local testing only::

    ALLOW_PRIVATE_CRAWL=true

permits private targets (default false). The override is read from the
environment at check time, not from config.Settings, so tests can flip
it with monkeypatched env vars.

Residual risk, stated plainly: this is a check-then-fetch guard, not
a fetch-time guard. DNS can change between the check and the fetch
(DNS rebinding), and a target that redirects to a private host is only
caught by the engine's post-redirect re-check, after the single
preflight request has already been made. A complete fix would pin the
resolved address (or validate each redirect hop before following it)
inside the fetch path; that is not done here, because the fetch path
is async httpx/Playwright with mocked clients in tests, and pinning
there is a bigger change than this patch. The check still closes the
straightforward hole: a crawl target that resolves to a private
address right now is refused before anything is fetched.

Raises:
    SSRFBlockedError: the target resolves to a non-public address.
    socket.gaierror: the hostname does not resolve at all. Callers
        turn that into "could not resolve / could not connect" (the
        fetch would fail on its own); it is not an SSRF finding.
    ValueError: the URL has no hostname.
"""
import ipaddress
import os
import socket
from urllib.parse import urlsplit


class SSRFBlockedError(ValueError):
    """The crawl target resolves to a non-public address."""


def allow_private_crawl() -> bool:
    """True only when ALLOW_PRIVATE_CRAWL=true (local testing only)."""
    return os.environ.get("ALLOW_PRIVATE_CRAWL", "").strip().lower() in ("1", "true", "yes")


# Explicit blocked networks (see the module docstring for why this is
# not ipaddress.is_private).
_BLOCKED_NETWORKS = [
    ipaddress.ip_network("127.0.0.0/8"),    # loopback (IPv4)
    ipaddress.ip_network("10.0.0.0/8"),     # RFC 1918 private
    ipaddress.ip_network("172.16.0.0/12"),  # RFC 1918 private
    ipaddress.ip_network("192.168.0.0/16"),  # RFC 1918 private
    ipaddress.ip_network("169.254.0.0/16"),  # link-local, incl. cloud metadata 169.254.169.254
    ipaddress.ip_network("0.0.0.0/8"),      # "this network" / unspecified source
    ipaddress.ip_network("100.64.0.0/10"),  # CGNAT shared address space (RFC 6598)
    ipaddress.ip_network("::1/128"),        # loopback (IPv6)
    ipaddress.ip_network("fc00::/7"),       # IPv6 unique-local
    ipaddress.ip_network("fe80::/10"),      # link-local (IPv6)
    ipaddress.ip_network("::/128"),         # unspecified (IPv6)
]


def _is_blocked_address(ip: ipaddress._BaseAddress) -> bool:
    """True when an address must never be a crawl target."""
    return any(ip in net for net in _BLOCKED_NETWORKS)


def validate_crawl_target(url: str) -> None:
    """Refuse a crawl target that resolves to a non-public address.

    Resolves the hostname with socket.getaddrinfo at check time and
    raises SSRFBlockedError naming the offending address(es) when any
    resolved address is blocked. Returns None when the target is
    public (or when ALLOW_PRIVATE_CRAWL=true). A hostname that does
    not resolve raises socket.gaierror from getaddrinfo.
    """
    host = urlsplit(url).hostname
    if not host:
        raise ValueError(f"Crawl target has no host: {url!r}")
    if allow_private_crawl():
        return
    infos = socket.getaddrinfo(host, None)
    blocked = sorted({str(ipaddress.ip_address(sa[0])) for *_r, sa in infos if _is_blocked_address(ipaddress.ip_address(sa[0]))})
    if blocked:
        raise SSRFBlockedError(
            f"Crawl target {host!r} resolves to a non-public address ({', '.join(blocked)}). "
            "Refusing to crawl loopback, private, link-local or unspecified addresses "
            "(SSRF guard). For local testing only, set ALLOW_PRIVATE_CRAWL=true."
        )
