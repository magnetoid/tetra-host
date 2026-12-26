"""Reading a small JSON document from an address that somebody outside gave us.

Such an address could lead into the server's own network, so only names on the public internet are
asked, and the connection goes to the very address that was checked: looking the name up again
could give another one.
"""

import asyncio
import json
import re
import socket
from collections.abc import Awaitable, Callable
from ipaddress import IPv4Address
from urllib.parse import urlsplit

import httpx

LONGEST_SECONDS = 5
LARGEST_BYTES = 10_240

# The last part of a public name starts with a letter, which no form of an IP address does.
_NAME = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z](?:[a-z0-9-]*[a-z0-9])?")
_PRINTABLE = re.compile(r"[!-~]+")
_JSON = re.compile(r"application/(?:[\w.+-]+\+)?json")

Resolve = Callable[[str], Awaitable[list[str]]]


class FetchRefused(Exception):
    """The address may not be asked, or what it answered is no use."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


async def fetch_public_json(
    url: str, *, resolve: Resolve | None = None, transport: httpx.AsyncBaseTransport | None = None
) -> tuple[dict, httpx.Headers]:
    """The JSON object at ``url``, and the headers it came with."""
    host, rest = _parts(url)
    try:
        async with asyncio.timeout(LONGEST_SECONDS):
            address = await _public_address(host, resolve or _look_up)
            return await _read(host, f"https://{address}{rest}", transport)
    except TimeoutError as exc:
        raise FetchRefused("It didn't answer in time.") from exc
    except (httpx.HTTPError, httpx.InvalidURL, OSError) as exc:
        raise FetchRefused("It can't be reached.") from exc


def _parts(url: str) -> tuple[str, str]:
    """The host, and what comes after it."""
    if not _PRINTABLE.fullmatch(url) or "\\" in url or "#" in url:
        raise FetchRefused("It isn't a web address.")
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise FetchRefused("It isn't a web address.") from exc
    host = parts.netloc.lower()
    # A port, a name with a password or an IPv6 address doesn't fit a name either.
    if parts.scheme != "https" or not _NAME.fullmatch(host):
        raise FetchRefused("Only public https addresses are asked.")
    steps = parts.path.lower().replace("%2e", ".").split("/")
    if not parts.path or "." in steps or ".." in steps:
        raise FetchRefused("The address needs a plain path.")
    return host, parts.path + (f"?{parts.query}" if parts.query else "")


async def _look_up(host: str) -> list[str]:
    # Only IPv4: some forms of IPv6 hide a private address.
    found = await asyncio.get_running_loop().getaddrinfo(
        host, 443, family=socket.AF_INET, type=socket.SOCK_STREAM
    )
    return [entry[4][0] for entry in found]


async def _public_address(host: str, resolve: Resolve) -> str:
    addresses = [IPv4Address(found) for found in await resolve(host)]
    if not addresses or any(not a.is_global or a.is_multicast for a in addresses):
        raise FetchRefused("It isn't on the public internet.")
    return str(addresses[0])


async def _read(
    host: str, url: str, transport: httpx.AsyncBaseTransport | None
) -> tuple[dict, httpx.Headers]:
    headers = {"Host": host, "Accept": "application/json", "Accept-Encoding": "identity"}
    async with (
        httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=False) as client,
        client.stream("GET", url, headers=headers, extensions={"sni_hostname": host}) as answer,
    ):
        if answer.status_code != 200:
            raise FetchRefused(f"It answered {answer.status_code}.")
        kind = answer.headers.get("content-type", "").partition(";")[0].strip().lower()
        # Unpacked, a few bytes could become gigabytes.
        if not _JSON.fullmatch(kind) or "content-encoding" in answer.headers:
            raise FetchRefused("It didn't answer with JSON.")
        body = b""
        async for part in answer.aiter_raw():
            body += part
            if len(body) > LARGEST_BYTES:
                raise FetchRefused("Its answer is too long.")
        try:
            document = json.loads(body)
        except (ValueError, RecursionError) as exc:
            raise FetchRefused("It didn't answer with JSON.") from exc
        if not isinstance(document, dict):
            raise FetchRefused("It didn't answer with JSON.")
        return document, answer.headers
