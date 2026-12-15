"""Who is really on the other end: client IP and scheme behind trusted reverse proxies.

Deployed chain (docs/DEPLOY.md §8):  browser -> tailscale serve (HTTPS, on the host) -> nginx (web container)
-> api.  Each hop appends the address it saw to X-Forwarded-For. A client can send its own X-Forwarded-For, so
the header is only believed for hops we trust, and it is read **right to left**: the first address that is not
one of our own proxies is the client. Anything to its left was written by the client and is ignored.

Settings:
* PM_TRUST_PROXY=true       honour X-Forwarded-For / X-Forwarded-Proto at all (false = use the socket peer).
* PM_TRUSTED_PROXIES=cidr,…  which peers are our proxies. Empty = only the direct peer is trusted (the
                             bundled nginx is the only thing that can reach the api container).
"""
from __future__ import annotations

import ipaddress
from typing import Iterable

Net = ipaddress.IPv4Network | ipaddress.IPv6Network


def parse_networks(raw: str | Iterable[str]) -> tuple[Net, ...]:
    items = raw.split(",") if isinstance(raw, str) else list(raw)
    out = []
    for item in (i.strip() for i in items):
        if item:
            out.append(ipaddress.ip_network(item, strict=False))   # a bad value fails loudly at startup
    return tuple(out)


def _ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    v = value.strip().strip('"')
    if v.startswith("[") and "]" in v:                               # [v6]:port
        v = v[1:v.index("]")]
    elif v.count(":") == 1:                                          # v4:port
        v = v.split(":", 1)[0]
    try:
        ip = ipaddress.ip_address(v)
    except ValueError:
        return None
    return ip.ipv4_mapped or ip if isinstance(ip, ipaddress.IPv6Address) else ip


def _trusted(ip, nets: tuple[Net, ...]) -> bool:  # noqa: ANN001
    return ip is not None and any(ip in n for n in nets)


def peer_is_trusted(peer: str, trust_proxy: bool, nets: tuple[Net, ...]) -> bool:
    if not trust_proxy:
        return False
    return True if not nets else _trusted(_ip(peer), nets)


def client_ip(peer: str, forwarded_for: str, trust_proxy: bool, nets: tuple[Net, ...]) -> str:
    """The real client address. Never raises; falls back to the socket peer."""
    if not peer_is_trusted(peer, trust_proxy, nets):
        return peer
    hops = [h for h in (x.strip() for x in forwarded_for.split(",")) if h]
    for hop in reversed(hops):
        ip = _ip(hop)
        if ip is None:                  # garbage in the chain: stop believing it, keep the last good answer
            break
        if not _trusted(ip, nets):
            return str(ip)
        peer = str(ip)                  # one of our proxies: keep walking left
    return peer


def forwarded_https(peer: str, forwarded_proto: str, trust_proxy: bool, nets: tuple[Net, ...]) -> bool:
    return peer_is_trusted(peer, trust_proxy, nets) and \
        forwarded_proto.split(",")[0].strip().lower() == "https"
