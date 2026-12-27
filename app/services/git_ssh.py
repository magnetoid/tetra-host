"""A deploy key for one call of git.

Git runs beside the clones of other teams, so the key is never in the service user's home, in an
agent or in a variable: it is a file that only this call is told about, and it goes with it. Nothing
of ssh's own settings counts either. The host must show the identity that is known for it, and is
reached at the address that was checked, whatever its name leads to a moment later.
"""

from __future__ import annotations

import hashlib
import os
import shlex
import shutil
import tempfile
import time
from base64 import b64decode, b64encode
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from app.services.public_address import public_address
from app.services.repository import Repository

# With the number of the process that made it, so that nobody else takes it for a leftover.
_FOLDER = "tetra-git-key-"
_DAY = 86400


@dataclass(frozen=True, slots=True)
class GitAccess:
    """How a team reads one repository."""

    repository: Repository
    # Empty: no key is offered, which shows who the host is without telling it anything.
    private_key: str = field(repr=False)
    # Lines of "type key". Empty: whoever answers is accepted, and ``SshCall.host_key`` says who it was.
    host_key: str = ""


@dataclass(frozen=True, slots=True)
class SshCall:
    env: dict[str, str]
    _hosts: Path

    def host_key(self) -> str:
        """The identity that the host showed, or had to show."""
        lines = (line.split() for line in self._hosts.read_text().splitlines())
        return "\n".join(f"{parts[1]} {parts[2]}" for parts in lines if len(parts) >= 3)


@asynccontextmanager
async def ssh_for(access: GitAccess) -> AsyncIterator[SshCall]:
    """Raises ``NotPublic`` before anything is written or connected."""
    host = access.repository.host
    address = await public_address(host)
    folder = Path(tempfile.mkdtemp(prefix=f"{_FOLDER}{os.getpid()}-"))
    try:
        hosts, key = folder / "hosts", folder / "key"
        hosts.write_text("".join(f"{host} {line}\n" for line in access.host_key.splitlines()))
        if access.private_key:
            with open(os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
                file.write(access.private_key)
        options = {
            "HostName": address,
            "HostKeyAlias": host,
            "UserKnownHostsFile": str(hosts),
            "GlobalKnownHostsFile": "/dev/null",
            "StrictHostKeyChecking": "yes" if access.host_key else "accept-new",
            "UpdateHostKeys": "no",
            "CheckHostIP": "no",
            "IdentitiesOnly": "yes",
            "IdentityAgent": "none",
            "PubkeyAuthentication": "yes" if access.private_key else "no",
            "BatchMode": "yes",
            "ConnectTimeout": "15",
            "ServerAliveInterval": "15",
        }
        command = ["ssh", "-F", "/dev/null"]
        if access.private_key:
            command += ["-i", str(key)]
        for name, value in options.items():
            command += ["-o", f"{name}={value}"]
        yield SshCall({"GIT_SSH_COMMAND": shlex.join(command), "GIT_SSH_VARIANT": "ssh"}, hosts)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def clear_old_files() -> None:
    """What a panel that was killed couldn't delete any more. Before the first deployment."""
    for folder in Path(tempfile.gettempdir()).glob(f"{_FOLDER}*"):
        if not _in_use(folder):
            shutil.rmtree(folder, ignore_errors=True)


def _in_use(folder: Path) -> bool:
    """By another panel that runs on this computer. No call of git takes a day."""
    maker = folder.name.removeprefix(_FOLDER).split("-")[0]
    if not maker.isdecimal() or int(maker) == os.getpid():
        return False
    try:
        os.kill(int(maker), 0)
    except PermissionError:
        pass  # it runs as somebody else
    except (OSError, OverflowError):  # nobody has it, or it is no number of a process
        return False
    try:
        return time.time() - folder.stat().st_mtime < _DAY
    except OSError:
        return False


def fingerprint(public: str) -> str:
    """Of a public key or a host's key, "type key", as ssh and the Git hosts write it."""
    digest = hashlib.sha256(b64decode(public.split()[1])).digest()
    return f"SHA256:{b64encode(digest).decode().rstrip('=')}"
