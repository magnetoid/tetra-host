"""A web address for git, read only from where it was checked.

Over https git looks a name up by itself, and goes wherever the server sends it on to. Beside the
panel run databases and other services that trust whoever is on the same network, so git is told
the address that was found public, and may not follow the server anywhere else.
"""

from __future__ import annotations

import re

from app.services.public_address import public_address
from app.services.repository import KNOWN_HOSTS

# Only what git and this read the same way: a host written with \, % or a second @ could be one for
# the check and another for git.
_ADDRESS = re.compile(
    r"(?P<scheme>https?|git)://(?P<who>[^\s/?#\\@]*@)?"
    r"(?P<host>\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9](?:[\w.-]*[A-Za-z0-9])?)(?P<port>:[0-9]{1,5})?(?P<path>/\S*)?",
    re.ASCII,
)
_PORTS = {"http": ":80", "https": ":443"}


def is_web_address(address: str) -> bool:
    return _ADDRESS.fullmatch(address) is not None


async def only_there(address: str) -> tuple[str, list[str]]:
    """What to call git with: the address, and options that go before git's command.

    Takes a web address. Raises ``NotPublic`` before anything is connected."""
    parts = _ADDRESS.fullmatch(address)
    if parts is None:
        raise ValueError("not a web address")
    host = parts["host"].strip("[]").lower()
    if host.removeprefix("www.") in KNOWN_HOSTS:
        # Public, and they send on only to repositories of their own that were renamed.
        return address, []
    found = await public_address(host)
    there = f"[{found}]" if ":" in found else found
    if parts["scheme"] == "git":
        # This protocol has no option for where a name leads, and nobody is sent on.
        return f"git://{there}{parts['port'] or ''}{parts['path'] or ''}", []
    options = ["-c", "http.followRedirects=false"]
    if found != host:
        options += ["-c", f"http.curloptResolve={host}{parts['port'] or _PORTS[parts['scheme']]}:{there}"]
    return address, options


def whole(address: str) -> str:
    """The same repository as hosts usually send on to: with https, and .git at the end. Empty if
    ``address`` is written that way."""
    parts = _ADDRESS.fullmatch(address)
    path = (parts["path"] or "").rstrip("/").removesuffix(".git") if parts else ""
    if not path or "?" in path or "#" in path:
        return ""
    scheme = "https" if parts["scheme"] == "http" and not parts["port"] else parts["scheme"]
    better = f"{scheme}://{parts['who'] or ''}{parts['host']}{parts['port'] or ''}{path}.git"
    return better if better != address else ""
