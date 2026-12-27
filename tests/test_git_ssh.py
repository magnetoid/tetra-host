"""Git reads a private repository with a key that is there for one call."""

import asyncio
import shlex
import stat
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import git_ssh
from app.services.builder import Builder, BuildError
from app.services.git_host_keys import HOST_KEYS
from app.services.git_ssh import GitAccess, clear_old_files, fingerprint
from app.services.public_address import NotPublic
from app.services.repository import repository_of

PRIVATE = "-----BEGIN OPENSSH PRIVATE KEY-----\nsecret\n-----END OPENSSH PRIVATE KEY-----\n"
SHA = "0123456789abcdef0123456789abcdef01234567"
UNKNOWN = "This repository doesn't know the panel's key."
OTHER_HOST = "The Git host isn't the one it was. Check its fingerprint before you go on."


@pytest.fixture(autouse=True)
def internet(monkeypatch, tmp_path):
    async def look(host):
        if host.startswith("inside"):
            raise NotPublic(host)
        return "140.82.121.4"

    monkeypatch.setattr(git_ssh, "public_address", look)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return tmp_path


def access(address="github.com/acme/shop", key=PRIVATE, host_key="ssh-ed25519 AAAA"):
    return GitAccess(repository_of(address), key, host_key)


def git(answer=(0, SHA, ""), *, shows="", during=None):
    """A builder, and what git was given each time it was to reach a server."""
    seen = []

    async def run(argv, cwd, env=None):
        if "GIT_SSH_COMMAND" not in (env or {}):
            seen.append(SimpleNamespace(argv=argv, env=env, options=[]))
            return (0, SHA, "")
        command = shlex.split(env["GIT_SSH_COMMAND"])
        key = Path(command[command.index("-i") + 1]) if "-i" in command else None
        hosts = Path(next(o for o in command if o.startswith("UserKnownHostsFile=")).split("=", 1)[1])
        seen.append(SimpleNamespace(
            argv=argv, env=env, options=command, key_path=key, hosts_path=hosts, hosts=hosts.read_text(),
            key=key.read_text() if key else "", key_mode=stat.S_IMODE(key.stat().st_mode) if key else 0,
            folder_mode=stat.S_IMODE(hosts.parent.stat().st_mode),
        ))
        if shows:
            hosts.write_text(f"github.com {shows}\n")
        if during:
            await during()
        return answer

    return Builder(runner=run), seen


def asked(seen):
    return [call for call in seen if call.options]


def test_git_gets_the_key_for_one_call_only():
    builder, seen = git()
    asyncio.run(builder.build_from_git("https://github.com/acme/shop", "main", project="shop", access=access()))
    (call,) = asked(seen)
    assert "clone" in call.argv and "ssh://git@github.com/acme/shop.git" in call.argv
    assert (call.key, call.key_mode, call.folder_mode) == (PRIVATE, 0o600, 0o700)
    assert call.hosts == "github.com ssh-ed25519 AAAA\n"
    assert call.options[:3] == ["ssh", "-F", "/dev/null"]
    for option in (
        "HostName=140.82.121.4", "HostKeyAlias=github.com", "IdentitiesOnly=yes", "IdentityAgent=none",
        "BatchMode=yes", "StrictHostKeyChecking=yes", "GlobalKnownHostsFile=/dev/null", "ConnectTimeout=15",
    ):
        assert option in call.options
    assert not call.hosts_path.parent.exists()
    assert not [part for other in seen for part in other.argv if "secret" in part]


def test_one_commit_is_fetched_the_same_way():
    builder, seen = git()
    asyncio.run(builder.clone("git@github.com:acme/shop.git", "main", "/d", commit=SHA, access=access()))
    (call,) = asked(seen)
    assert "fetch" in call.argv and "ssh://git@github.com/acme/shop.git" in call.argv and SHA in call.argv


@pytest.mark.parametrize("end", [RuntimeError, asyncio.CancelledError])
def test_the_file_goes_whatever_happens(end, internet):
    async def stop():
        raise end

    builder, seen = git(during=stop)
    with pytest.raises(end):
        asyncio.run(builder.clone("github.com", "main", "/d", access=access()))
    assert asked(seen) and list(internet.iterdir()) == []


def test_two_calls_at_once_have_files_of_their_own(internet):
    async def both():
        waiting = asyncio.Barrier(2)

        async def meet():
            await waiting.wait()

        builder, seen = git(during=meet)
        await asyncio.gather(*(builder.clone("x", "main", f"/{n}", access=access()) for n in "ab"))
        return asked(seen)

    one, two = asyncio.run(both())
    assert one.key_path != two.key_path and one.hosts_path != two.hosts_path
    assert list(internet.iterdir()) == []


def test_the_file_is_not_in_the_folder_that_is_built():
    builder, seen = git()
    asyncio.run(builder.build_from_git("x", "main", project="shop", access=access()))
    assert not str(asked(seen)[0].key_path).startswith(builder.workdir + "/")


def test_a_host_that_isnt_public_is_never_asked(internet):
    builder, seen = git()
    inside = access("git@inside.example.com:acme/shop.git")
    with pytest.raises(BuildError) as refused:
        asyncio.run(builder.clone("x", "main", "/d", access=inside))
    assert refused.value.code == 422
    assert refused.value.message == (
        "This Git host isn't reachable from the internet, so the panel doesn't connect to it."
    )
    assert asyncio.run(builder.readable("x", access=inside)).reason == "not_public"
    assert not seen and list(internet.iterdir()) == []


@pytest.mark.parametrize("address", ["git@inside.example.com:acme/shop.git", "ssh://git@github.com/acme/shop"])
def test_an_ssh_address_without_a_key_connects_nowhere(address):
    builder, seen = git()
    with pytest.raises(BuildError) as refused:
        asyncio.run(builder.clone(address, "main", "/d"))
    assert refused.value.message == UNKNOWN
    assert asyncio.run(builder.readable(address)).reason == "no_access"
    assert not seen


def test_a_new_host_is_accepted_once_and_reported():
    builder, seen = git(shows="ssh-ed25519 BBBB")
    read = asyncio.run(builder.readable("x", access=access(host_key="")))
    assert (read.ok, read.host_key) == (True, "ssh-ed25519 BBBB")
    (call,) = asked(seen)
    assert "StrictHostKeyChecking=accept-new" in call.options and call.hosts == ""
    assert "ls-remote" in call.argv


def test_without_a_private_half_no_key_is_offered():
    builder, seen = git(shows="ssh-ed25519 BBBB")
    asyncio.run(builder.readable("x", access=access(key="", host_key="")))
    (call,) = asked(seen)
    assert "-i" not in call.options and "PubkeyAuthentication=no" in call.options


def test_another_port_and_user():
    builder, seen = git()
    asyncio.run(builder.readable("x", access=access("ssh://code@git.example.com:2222/a/b")))
    (call,) = asked(seen)
    assert "ssh://code@git.example.com:2222/a/b" in call.argv and "HostKeyAlias=git.example.com" in call.options


def test_files_from_before_a_restart_are_cleared(internet):
    old, other = internet / "tetra-git-key-abc", internet / "somebody-elses"
    for folder in (old, other):
        folder.mkdir()
        (folder / "key").write_text("x")
    clear_old_files()
    assert not old.exists() and other.exists()


def test_a_key_isnt_in_the_repr():
    assert "secret" not in repr(access())


CHANGED = f"{'@' * 59}\n@    WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!     @\n{'x' * 600}\nHost key verification failed.\n"


@pytest.mark.parametrize(("said", "reason", "message"), [
    ("git@github.com: Permission denied (publickey).", "no_access", UNKNOWN),
    ("ERROR: Repository not found.\nfatal: Could not read from remote repository.", "no_access", UNKNOWN),
    ("remote: The project you were looking for could not be found or you don't have permission", "no_access", UNKNOWN),
    ("Host key verification failed.", "host_changed", OTHER_HOST),
    (CHANGED, "host_changed", OTHER_HOST),
    ("ssh: connect to host x port 22: Connection timed out", "no_answer", None),
])
def test_failures_in_plain_words(said, reason, message):
    builder, _ = git(answer=(128, "", said))
    assert asyncio.run(builder.readable("x", access=access())).reason == reason
    with pytest.raises(BuildError) as failed:
        asyncio.run(builder.clone("x", "main", "/d", access=access()))
    assert (message or "Connection timed out") in failed.value.message


@pytest.mark.parametrize(("said", "reason"), [
    ("fatal: could not read Username for 'https://github.com': terminal prompts disabled", "no_access"),
    ("remote: Repository not found.", "no_access"),
    ("fatal: unable to access: Could not resolve host", "no_answer"),
])
def test_a_web_address_is_checked_without_a_key(said, reason):
    async def run(argv, cwd, env=None):
        assert "ls-remote" in argv and "https://github.com/acme/shop" in argv
        return 128, "", said

    assert asyncio.run(Builder(runner=run).readable("https://github.com/acme/shop")).reason == reason


def test_a_check_doesnt_wait_for_ever(monkeypatch):
    monkeypatch.setattr("app.services.builder.CHECK_SECONDS", 0.05)

    async def run(argv, cwd, env=None):
        await asyncio.sleep(30)

    assert asyncio.run(Builder(runner=run).readable("https://github.com/acme/shop")).reason == "no_answer"


def test_the_shipped_host_keys_are_the_published_ones():
    prints = {host: {fingerprint(line) for line in keys.splitlines()} for host, keys in HOST_KEYS.items()}
    assert prints == {
        "github.com": {
            "SHA256:uNiVztksCsDhcc0u9e8BujQXVUpKZIDTMczCvj3tD2s",
            "SHA256:p2QAMXNIC1TJYWeIOttrVc98/R1BUFWu3/LiyKgUfQM",
            "SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU",
        },
        "gitlab.com": {
            "SHA256:ROQFvPThGrW4RuWLoL9tq9I9zJ42fK4XywyRtbOz/EQ",
            "SHA256:HbW3g8zUjNSksFbqTiUWPWg2Bq1x8xdGUrliXFzSnUw",
            "SHA256:eUXGGm1YGsMAS7vkcx6JOJdOGHPem5gQp4taiCfCLB8",
        },
        "bitbucket.org": {
            "SHA256:46OSHA1Rmj8E8ERTC6xkNcmGOw9oFxYr0WF6zWW8l1E",
            "SHA256:FC73VB6C4OQLSCrjEayhMp9UMxS97caD/Yyi2bhW/J0",
            "SHA256:ybgmFkzwOSotHTHLJgHO0QN8L0xErw6vd0VhFA9m3SM",
        },
    }
