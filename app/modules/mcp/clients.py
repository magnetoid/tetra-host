"""Who an AI app is that asks to connect: what it says about itself at its own address.

Its ``client_id`` is that address (a Client ID Metadata Document), so nobody can claim to be an
app without holding its website. The name is only what the app calls itself.
"""

import re
import unicodedata
from dataclasses import dataclass
from time import monotonic as _now
from urllib.parse import SplitResult, urlsplit

import httpx

from app.rate_limit import InMemoryRateLimiter
from app.services.public_fetch import FetchRefused, fetch_public_json

LONGEST_NAME = 60
_LOCAL = frozenset({"localhost", "127.0.0.1", "::1"})
_FETCHES, _FETCH_WINDOW = 10, 300
_KEEP_LEAST, _KEEP_MOST = 300, 86_400
_KEPT_AT_MOST = 200
_MAX_AGE = re.compile(r"(?:^|[\s,])max-age=(\d{1,10})(?=$|[\s,])", re.IGNORECASE)
_PRINTABLE = re.compile(r"[!-~]+")


@dataclass(frozen=True)
class AiAppClient:
    client_id: str
    name: str
    host: str
    redirect_uris: tuple[str, ...]


class NotVerified(Exception):
    """It isn't known who asks, so nobody is sent anywhere. ``message`` is ready to show."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


# Letters that look like nothing.
_BLANK = "\u115f\u1160\u2800\u3164\uffa0"
_LIKE_A_WEBSITE = re.compile(r"\w[\w.-]*\.[^\W\d_][\w-]+")

# What apps said about themselves, and until when it is believed. Oldest first.
_kept: dict[str, tuple[float, AiAppClient]] = {}


async def describe(client_id: str, person_id: str, limiter: InMemoryRateLimiter) -> AiAppClient:
    kept = _kept.get(client_id)
    if kept is not None and _now() < kept[0]:
        return kept[1]
    asked = await limiter.check(f"ai-app-described:{person_id}", _FETCHES, _FETCH_WINDOW)
    if not asked.allowed:
        raise NotVerified("You tried many AI apps in a short time. Try again in a few minutes.")
    try:
        document, headers = await fetch_public_json(client_id)
    except FetchRefused as exc:
        raise NotVerified(f"Tetra couldn't check which app this is. {exc.reason}") from exc
    client = _read(client_id, document)
    _kept.pop(client_id, None)
    _kept[client_id] = (_now() + _keep_for(headers), client)
    while len(_kept) > _KEPT_AT_MOST:
        del _kept[next(iter(_kept))]
    return client


def _read(client_id: str, document: dict) -> AiAppClient:
    if document.get("client_id") != client_id:
        raise NotVerified("This app gives another address as its own, so Tetra can't tell who it is.")
    name, listed = document.get("client_name"), document.get("redirect_uris")
    addresses = tuple(a for a in listed if isinstance(a, str)) if isinstance(listed, list) else ()
    if not isinstance(name, str) or not name or not addresses:
        raise NotVerified("This app doesn't say enough about itself to be connected.")
    if not _comes_without_a_key(document):
        raise NotVerified(
            "This app signs its requests with a key, which Tetra doesn't check yet. "
            "Connect it with a key from the AI apps page."
        )
    host = urlsplit(client_id).hostname or ""
    return AiAppClient(client_id, _name(name, host), host, addresses)


def _comes_without_a_key(document: dict) -> bool:
    """The list decides when there is one: ChatGPT prefers a key, but can do without."""
    several = document.get("token_endpoint_auth_methods_supported")
    if isinstance(several, list):
        return "none" in several
    return document.get("token_endpoint_auth_method") in (None, "none")


def _name(said: str, host: str) -> str:
    """What the app calls itself, or its website when that says nothing or names another website:
    only the website is checked, and a name must not pass for it."""
    name = _plain(said)
    others = {found.casefold() for found in _LIKE_A_WEBSITE.findall(name)} - {host.casefold()}
    return host if others or not any(c.isalnum() for c in name) else name


def _plain(name: str) -> str:
    """Without what can't be seen, or could turn the text around."""
    shown = unicodedata.normalize("NFKC", name).replace("\u3002", ".")
    shown = "".join(" " if c.isspace() or c in _BLANK else c for c in shown)
    shown = "".join(c for c in shown if unicodedata.category(c)[0] != "C")
    return " ".join(shown.split())[:LONGEST_NAME].strip()


def _keep_for(headers: httpx.Headers) -> int:
    said = _MAX_AGE.search(headers.get("cache-control", ""))
    return min(max(int(said[1]) if said else 0, _KEEP_LEAST), _KEEP_MOST)


def redirect_allowed(client: AiAppClient, redirect_uri: str) -> bool:
    """Whether the answer may go there: only where the app itself says, letter by letter. A program
    on the person's own computer takes any free port, so there the port doesn't count."""
    asked = _safe(redirect_uri)
    if asked is None:
        return False
    if redirect_uri in client.redirect_uris:
        return True
    if not is_local(redirect_uri):
        return False
    return any(
        listed is not None and _without_port(listed) == _without_port(asked)
        for listed in map(_safe, client.redirect_uris)
    )


def is_local(address: str) -> bool:
    """Whether a program on the person's own computer is there."""
    parts = urlsplit(address)
    return parts.scheme == "http" and parts.hostname in _LOCAL


def _without_port(parts: SplitResult) -> tuple[str, str | None, str, str]:
    return parts.scheme, parts.hostname, parts.path, parts.query


def _safe(address: str) -> SplitResult | None:
    """The parts of an address that a browser may be sent to. None for all others, above all
    ``javascript:``, which would run in the console."""
    if not _PRINTABLE.fullmatch(address) or "\\" in address or "#" in address:
        return None
    try:
        parts = urlsplit(address)
        parts.port  # noqa: B018 - reading it checks it
    except ValueError:
        return None
    if not parts.hostname or "@" in parts.netloc:
        return None
    if parts.scheme != "https" and not is_local(address):
        return None
    return parts
