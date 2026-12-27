"""A private repository on a Git server that is really there: an ``sshd`` of this test alone.

Skipped where there is no ``sshd``. ``TETRA_REAL_GIT=1`` makes that a failure, for CI.
"""

import asyncio
import getpass
import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.db import session_scope
from app.services import git_ssh
from app.services.builder import HOST_CHANGED, NO_ACCESS, Builder, BuildError
from app.services.deploy_keys import DeployKeys

SSHD = shutil.which("sshd") or next((p for p in ("/usr/sbin/sshd",) if Path(p).exists()), None)
TEAM = "team-a"


def _run(*argv: str, cwd: Path | None = None) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
    return subprocess.run(argv, cwd=cwd, env=env, check=True, capture_output=True, text=True, timeout=30).stdout


@pytest.fixture
def server(client, monkeypatch):
    if SSHD is None:
        if os.environ.get("TETRA_REAL_GIT") == "1":
            pytest.fail("sshd isn't installed")
        pytest.skip("sshd isn't installed")

    async def here(host):
        return "127.0.0.1"

    # The only thing that isn't real: the panel wouldn't connect to this computer.
    monkeypatch.setattr(git_ssh, "public_address", here)
    # Short: sshd refuses long paths, and pytest's own are long on a Mac.
    folder = Path(tempfile.mkdtemp(prefix="tetra-sshd-", dir="/tmp")).resolve()
    work, bare = folder / "work", folder / "shop.git"
    _run("git", "init", "--quiet", "--initial-branch=main", str(work))
    (work / "hello.txt").write_text("private")
    _run("git", "add", ".", cwd=work)
    _run("git", "-c", "user.name=Ada", "-c", "user.email=ada@example.com", "commit", "--quiet", "-m", "First", cwd=work)
    _run("git", "clone", "--quiet", "--bare", str(work), str(bare))
    authorized = folder / "authorized_keys"
    authorized.touch(mode=0o600)
    with socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        port = found.getsockname()[1]
    state = SimpleNamespace(process=None)

    def start() -> None:
        """With a new identity each time."""
        if state.process:
            state.process.terminate()
            state.process.wait(10)
        host_key = folder / "host_key"
        for old in (host_key, folder / "host_key.pub"):
            old.unlink(missing_ok=True)
        _run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(host_key))
        config = folder / "sshd_config"
        config.write_text("\n".join([
            f"Port {port}", "ListenAddress 127.0.0.1", f"HostKey {host_key}", f"PidFile {folder / 'pid'}",
            f"AuthorizedKeysFile {authorized}", "StrictModes no", "PasswordAuthentication no",
            "KbdInteractiveAuthentication no", "UsePAM no",
        ]) + "\n")
        state.process = subprocess.Popen(
            [SSHD, "-D", "-e", "-f", str(config)], stdout=subprocess.DEVNULL, stderr=open(folder / "log", "a")
        )
        for _ in range(100):
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    return
            time.sleep(0.1)
        pytest.fail((folder / "log").read_text())

    start()
    try:
        yield SimpleNamespace(
            address=f"ssh://{getpass.getuser()}@git.example.com:{port}{bare}", restart=start, folder=folder,
            allow=lambda public: authorized.write_text(public + "\n"),
            log=lambda: (folder / "log").read_text(),
        )
    finally:
        state.process.terminate()
        state.process.wait(10)
        shutil.rmtree(folder, ignore_errors=True)


def do(work):
    async def run():
        async with session_scope() as session:
            return await work(DeployKeys(session, Builder()))

    return asyncio.run(run())


def check(server):
    return do(lambda keys: keys.check(TEAM, server.address))


def clone(server, name="copy") -> Path:
    into = server.folder / name
    access = do(lambda keys: keys.access(TEAM, server.address))
    asyncio.run(Builder().clone(server.address, "main", str(into), access=access))
    return into


def left_behind() -> list[Path]:
    return list(Path(tempfile.gettempdir()).glob(f"tetra-git-key-{os.getpid()}-*"))


def test_a_private_repository_from_the_key_to_the_code(server):
    key = do(lambda keys: keys.make(TEAM, server.address)).waiting
    before = check(server)
    assert (before.readable, before.reason) == (False, NO_ACCESS), server.log()
    server.allow(key.public_key)
    after = check(server)
    assert after.readable, server.log()
    assert after.key.in_use.fingerprint == key.fingerprint and after.key.host_fingerprint
    copy = clone(server)
    assert (copy / "hello.txt").read_text() == "private"
    assert "PRIVATE KEY" not in (copy / ".git" / "config").read_text()
    sha = _run("git", "rev-parse", "HEAD", cwd=copy).strip()
    access = do(lambda keys: keys.access(TEAM, server.address))
    one = server.folder / "one"
    assert asyncio.run(Builder().clone(server.address, "main", str(one), commit=sha, access=access)) == sha
    assert left_behind() == []


def test_another_identity_of_the_host_stops_it_until_it_is_accepted(server):
    server.allow(do(lambda keys: keys.make(TEAM, server.address)).waiting.public_key)
    assert check(server).readable, server.log()
    server.restart()
    with pytest.raises(BuildError, match="The Git host isn't the one it was"):
        clone(server)
    changed = check(server)
    assert (changed.readable, changed.reason) == (False, HOST_CHANGED)
    offered = changed.key.offered_host_fingerprint
    assert offered and offered != changed.key.host_fingerprint
    do(lambda keys: keys.accept_host(TEAM, server.address, offered))
    assert check(server).readable
    assert (clone(server) / "hello.txt").exists()
    assert left_behind() == []
