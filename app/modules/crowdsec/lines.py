"""A line of the router's log, the way CrowdSec reads Caddy's.

Made anew from the few fields that CrowdSec looks at, so that nothing else of a request goes on. Who asked
has to be right: later, whoever is found here is kept out. So a header counts only when the one who could
have written it is known.
"""

import json
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
from typing import Any

from app.services.cloudflare_ranges import is_cloudflare

# Of this server and its containers. Nobody outside has one.
_INSIDE = [
    ip_network(block)
    for block in (
        "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
        "192.168.0.0/16", "::/128", "::1/128", "fc00::/7", "fe80::/10",
    )
]
_LONGEST_PATH = 2000
_LONGEST_AGENT = 500


def _address(text: str) -> IPv4Address | IPv6Address | None:
    try:
        address = ip_address(text.strip())
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def _inside(address: IPv4Address | IPv6Address) -> bool:
    return any(address in block for block in _INSIDE)


def _who_asked(headers: dict[str, str], nearest: str) -> str | None:
    """Whoever opened the connection. When that was the web server before the router, the last address it
    added. When that in turn is Cloudflare, the one that Cloudflare names."""
    address = _address(nearest)
    if address is not None and _inside(address):
        address = _address(headers.get("x-forwarded-for", "").split(",")[-1])
    if address is not None and is_cloudflare(address):
        address = _address(headers.get("cf-connecting-ip", ""))
        if address is not None and is_cloudflare(address):
            return None
    return None if address is None or _inside(address) else str(address)


def _first(headers: Any) -> dict[str, str]:
    return {name.lower(): str(values[0]) for name, values in (headers or {}).items() if values}


def for_engine(text: str) -> str | None:
    """None for a line that isn't a request, or of which nobody knows who asked."""
    try:
        said = json.loads(text)
        if not str(said["logger"]).startswith("http.log.access"):
            return None
        request = said["request"]
        headers = _first(request.get("headers"))
        who = _who_asked(headers, str(request.get("remote_ip") or ""))
        if who is None:
            return None
        # CrowdSec asks whether a password was wanted, and nothing else about the answer.
        wants = _first(said.get("resp_headers")).get("www-authenticate", "").split(" ")[0]
        return json.dumps({
            "ts": float(said["ts"]), "logger": str(said["logger"]), "status": int(said["status"]),
            "request": {
                "client_ip": who, "remote_ip": who, "method": str(request["method"]),
                "proto": str(request.get("proto") or "HTTP/1.1"),
                "host": str(request["host"]).lower().partition(":")[0],
                # What follows ? or # can hold names and keys.
                "uri": str(request["uri"]).partition("?")[0].partition("#")[0][:_LONGEST_PATH],
                "headers": {"User-Agent": [headers.get("user-agent", "")[:_LONGEST_AGENT]]},
            },
            "resp_headers": {"Www-Authenticate": [wants]} if wants else {},
        })
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError):
        return None
