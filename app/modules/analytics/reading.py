"""What one line of the router's log says. The visitor's address and browser are only read here and in
counting.py, never kept."""

import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from app.modules.analytics.countries import country_of
from app.modules.analytics.robots import robot_name

# An answer of more bytes is a download.
DOWNLOAD = 10_000_000


@dataclass(frozen=True)
class Hit:
    """One request that the router answered."""

    at: int
    host: str
    path: str
    status: int
    size: int
    robot: bool
    # A page that a person opened, and not a picture, a script or a part of a page.
    page: bool
    came_from: str
    address: str
    agent: str
    # Two letters, or "" when it isn't known.
    country: str = ""
    # "phone", "tablet", "computer" or "".
    device: str = ""
    # "" for a person.
    robot_name: str = ""
    # None when the log doesn't say it, or when it says nothing about how fast the site is.
    milliseconds: int | None = None


def read_line(text: str) -> Hit | None:
    """A line of the router's log. None when it isn't about a request."""
    try:
        said = json.loads(text)
        if not str(said["logger"]).startswith("http.log.access"):
            return None
        request = said["request"]
        headers = {k.lower(): str(v[0]) for k, v in (request.get("headers") or {}).items() if v}
        answered = {k.lower(): str(v[0]) for k, v in (said.get("resp_headers") or {}).items() if v}
        status, method = int(said["status"]), str(request["method"])
        agent = headers.get("user-agent", "")
        name = robot_name(agent)
        robot = bool(name)
        size, address = int(said.get("size") or 0), _address(headers, str(request.get("remote_ip") or ""))
        return Hit(
            at=int(said["ts"]), host=_host(str(request["host"])), path=_path(str(request["uri"])),
            status=status, size=size, robot=robot,
            page=method == "GET" and not robot and _is_page(status, headers, answered),
            came_from=_website(headers.get("referer", "")),
            address=address, agent=agent, country=_country(headers, address), device=device_of(agent),
            robot_name=name, milliseconds=_milliseconds(said.get("duration"), status, size, answered),
        )
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        return None


def _is_page(status: int, headers: dict[str, str], answered: dict[str, str]) -> bool:
    if "1" in (headers.get("dnt"), headers.get("sec-gpc")):
        return False
    if "prefetch" in headers.get("sec-purpose", "") + headers.get("purpose", ""):
        return False
    if headers.get("sec-fetch-dest", "document") != "document":
        return False
    if status == 304:
        # The browser had the page already. The answer doesn't say what it was.
        return "text/html" in headers.get("accept", "")
    return status == 200 and answered.get("content-type", "").startswith("text/html")


def _address(headers: dict[str, str], nearest: str) -> str:
    """Cloudflare says whose request it passes on. Else it is the last that the web server before
    the router added; what is in front of that anybody can write."""
    if known := headers.get("cf-connecting-ip"):
        return known
    return headers.get("x-forwarded-for", "").split(",")[-1].strip() or nearest


def _host(host: str) -> str:
    return re.sub(r":\d+$", "", host.lower())


def _path(uri: str) -> str:
    # What follows ? or # can hold names and keys. A database refuses some of the unprintable.
    path = "".join(c for c in re.split(r"[?#]", uri, maxsplit=1)[0] if c.isprintable())[:500]
    return path if path.startswith("/") else "/"


def _website(referer: str) -> str:
    try:
        website = urlsplit(referer).hostname or ""
    except ValueError:
        return ""
    return "".join(c for c in website if c.isprintable())[:255]


def _country(headers: dict[str, str], address: str) -> str:
    """Cloudflare says it beside whose request it passes on. Without that anybody could have written it."""
    said = headers.get("cf-ipcountry", "")
    if "cf-connecting-ip" in headers and re.fullmatch("[A-Z]{2}", said) and said != "XX":
        return said
    return country_of(address)


def device_of(agent: str) -> str:
    """What it was opened on. An Android that doesn't say "Mobile" is a tablet."""
    if "iPad" in agent or "Tablet" in agent or ("Android" in agent and "Mobile" not in agent):
        return "tablet"
    if "iPhone" in agent or "Mobile" in agent:
        return "phone"
    return "computer" if re.search("Windows|Macintosh|Linux|CrOS", agent) else ""


def _milliseconds(seconds: Any, status: int, size: int, answered: dict[str, str]) -> int | None:
    """How long the answer took, and None for what is long by itself: a connection that stays open, and
    a download."""
    if not isinstance(seconds, int | float) or seconds < 0:
        return None
    if status == 101 or size > DOWNLOAD or answered.get("content-type", "").startswith("text/event-stream"):
        return None
    return round(seconds * 1000)
