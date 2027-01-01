"""Whether an address that somebody typed can be asked for an answer."""

from urllib.parse import urlsplit, urlunsplit

import httpx


def without_secrets(url: str) -> str:
    """Where it is, for the audit log: a user, a password, a query and what follows # may let somebody in."""
    try:
        parts = urlsplit(url.strip())
        return urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], parts.path, "", ""))
    except ValueError:
        return ""


def is_web_address(url: str) -> bool:
    """``https://shop.example:abc`` starts well too, but nothing can be asked there."""
    try:
        parsed = httpx.URL(url.strip())
        return (
            parsed.scheme in ("http", "https") and bool(parsed.host)
            and (parsed.port is None or 0 < parsed.port < 65536)
        )
    except (httpx.InvalidURL, ValueError):
        return False
