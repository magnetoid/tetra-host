"""A web address for git, read only from where it was checked.

Over https git looks a name up by itself, and goes wherever the server sends it on to. Beside the
panel run databases and other services that trust whoever is on the same network, so git is told
the addresses that were found public, and doesn't follow the server. Where that sends on to is
checked like an address that somebody typed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin

from app.services.public_address import public_addresses
from app.services.repository import KNOWN_HOSTS

# Only what git and this read the same way: a host written with \, % or a second @ could be one for
# the check and another for git.
_ADDRESS = re.compile(
    r"(?P<scheme>https?|git)://(?P<who>[^\s/?#\\@]*@)?"
    r"(?P<host>\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9](?:[\w.-]*[A-Za-z0-9])?)(?P<port>:[0-9]{1,5})?(?P<path>/\S*)?",
    re.ASCII,
)
# In an address of the git protocol git looks for a host in the path as well, written as @[host].
_PLAIN_PATH = re.compile(r"[\w./~+-]*", re.ASCII)
_PORTS = {"http": ":80", "https": ":443"}

# With these git writes down what a server answers, without passwords.
TRACE = {"GIT_TRACE_CURL": "1", "GIT_TRACE_CURL_NO_DATA": "1"}
_LOCATION = re.compile(r"Recv header:[ \t]*location:[ \t]*(\S+)", re.IGNORECASE)
_REPOSITORY = re.compile(r"(.+?)/info/refs(?:\?\S*)?")


@dataclass(frozen=True, slots=True)
class Way:
    """What git is called with."""

    address: str
    # They go before git's command.
    options: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)


def _parts(address: str) -> re.Match[str] | None:
    parts = _ADDRESS.fullmatch(address)
    if parts and parts["scheme"] == "git" and (parts["who"] or not _PLAIN_PATH.fullmatch(parts["path"] or "")):
        return None
    return parts


def is_web_address(address: str) -> bool:
    return _parts(address) is not None


async def only_there(address: str) -> Way:
    """Takes a web address. Raises ``NotPublic`` before anything is connected."""
    parts = _parts(address)
    if parts is None:
        raise ValueError("not a web address")
    host, port = parts["host"].strip("[]").lower(), parts["port"] or ""
    options = ["-c", "http.followRedirects=false"]
    if host.removeprefix("www.") in KNOWN_HOSTS:
        return Way(address, options)
    found = [f"[{one}]" if ":" in one else one for one in await public_addresses(host)]
    if parts["scheme"] == "git":
        # This protocol has no option for where a name leads.
        return Way(
            f"git://{found[0]}{port}{parts['path'] or ''}", env={"GIT_OVERRIDE_VIRTUAL_HOST": f"{parts['host']}{port}"}
        )
    if not parts["host"].startswith("["):  # a number has nothing to look up
        options += ["-c", f"http.curloptResolve={host}{port or _PORTS[parts['scheme']]}:{','.join(found)}"]
    return Way(address, options)


def sent_on_to(address: str, trace: str) -> str:
    """The repository that a server sends on to, from what git wrote down when it asked for
    ``address``. Empty when that is something else, such as a page to sign in."""
    here = _parts(address)
    places = _LOCATION.findall(trace)
    if here is None or not places:
        return ""
    asked = f"{address.rstrip('/')}/info/refs?service=git-upload-pack"
    try:
        found = _REPOSITORY.fullmatch(urljoin(asked, places[-1]))
    except ValueError:  # the server may write anything there
        return ""
    there = _parts(found[1]) if found else None
    if there is None or there["scheme"] == "git":
        return ""
    safe = there["host"].lower() == here["host"].lower() and (there["scheme"] == "https" or here["scheme"] == "http")
    who = (there["who"] or here["who"] or "") if safe else ""
    return f"{there['scheme']}://{who}{there['host']}{there['port'] or ''}{there['path'] or ''}"
