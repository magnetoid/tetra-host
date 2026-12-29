"""Which repository an address means, and how it is reached over SSH."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

KNOWN_HOSTS = ("github.com", "gitlab.com", "bitbucket.org")

_SCP_STYLE = re.compile(r"([A-Za-z0-9_][\w.-]*)@([A-Za-z0-9][\w.-]*):(?!//)([\w./~-]+)", re.ASCII)
_USER = re.compile(r"[A-Za-z0-9_][\w.-]*", re.ASCII)
_HOST = re.compile(r"[A-Za-z0-9][\w.-]*", re.ASCII)
_PATH = re.compile(r"[\w./~+@%-]+", re.ASCII)


@dataclass(frozen=True, slots=True)
class Repository:
    host: str
    port: int
    user: str
    # Without a slash in front. As it was typed on a host whose rules the panel doesn't know.
    path: str
    # Counted from the home of ``user``, as in git@host:acme/shop.git. An ssh:// address can't say that.
    from_home: bool = False

    @property
    def key(self) -> str:
        """The same for every way to write this repository, and an address of it as well.

        On a host whose rules the panel doesn't know, another user or another place to count the
        path from may well be another repository."""
        whole = f"{self.host}/{self.path}" if self.host in KNOWN_HOSTS else self.ssh_url
        return whole.removesuffix(".git")

    @property
    def ssh_url(self) -> str:
        if self.from_home:
            return f"{self.user}@{self.host}:{self.path}"
        port = "" if self.port == 22 else f":{self.port}"
        return f"ssh://{self.user}@{self.host}{port}/{self.path}"


def repository_of(address: str) -> Repository | None:
    """None when there is no way to know its SSH address: a host other than the three big ones
    says nothing about that in its web address."""
    address = address.strip()
    if scp := _SCP_STYLE.fullmatch(address):
        user, host, path = scp.groups()
        return _made(host, 22, user, path, from_home=not path.startswith("/"))
    try:
        parts = urlsplit(address if "://" in address else f"https://{address}")
        host, port = parts.hostname or "", parts.port
    except ValueError:
        return None
    if parts.scheme == "ssh":
        return _made(host, port or 22, parts.username or "git", parts.path)
    host = host.removeprefix("www.")
    if parts.scheme in ("https", "http") and host in KNOWN_HOSTS:
        return _made(host, 22, "git", parts.path)
    return None


def same_repository(one: str, other: str) -> bool:
    """Whether two addresses mean the same one, however they are written."""
    a, b = repository_of(one), repository_of(other)
    return one == other or (a is not None and b is not None and a.key == b.key)


def _made(host: str, port: int, user: str, path: str, *, from_home: bool = False) -> Repository | None:
    host, path = host.lower(), path.strip("/")
    if not (_HOST.fullmatch(host) and _USER.fullmatch(user) and _PATH.fullmatch(path) and port):
        return None
    if host in KNOWN_HOSTS:
        # These take any capitals, one user and one port.
        return Repository(host, 22, "git", f"{path.lower().removesuffix('.git')}.git")
    return Repository(host, port, user, path, from_home)


def add_key_url(repository: Repository) -> str:
    """The page where a deploy key is added. Empty for a host the panel doesn't know."""
    path = quote(repository.path.removesuffix(".git"), safe="/")
    return {
        "github.com": f"https://github.com/{path}/settings/keys/new",
        "gitlab.com": f"https://gitlab.com/{path}/-/settings/repository#js-deploy-keys-settings",
        "bitbucket.org": f"https://bitbucket.org/{path}/admin/access-keys/",
    }.get(repository.host, "")
