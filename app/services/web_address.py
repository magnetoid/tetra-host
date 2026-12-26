"""Whether an address that somebody typed can be asked for an answer."""

import httpx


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
