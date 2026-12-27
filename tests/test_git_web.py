"""Over https git reads only from the address that was checked, and doesn't follow the host elsewhere."""

import asyncio
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.services import git_web
from app.services.builder import Builder, BuildError
from app.services.public_address import NotPublic, public_address

SHA = "0123456789abcdef0123456789abcdef01234567"
NOT_PUBLIC = "This Git host isn't reachable from the internet, so the panel doesn't connect to it."
SENT_ON = "The Git host sends this address on to another one. Enter that one."
MOVED = "fatal: unable to access 'x': The requested URL returned error: 301"


def leads_to(monkeypatch, address):
    async def look(host):
        if host.startswith("inside"):
            raise NotPublic(host)
        return address

    monkeypatch.setattr(git_web, "public_address", look)


@pytest.fixture(autouse=True)
def internet(monkeypatch):
    leads_to(monkeypatch, "140.82.121.4")


def git(*answers):
    """A builder with these answers of git, one after the other, and what git was called with."""
    seen, left = [], list(answers)

    async def run(argv, cwd, env=None):
        if "ls-remote" in argv or "clone" in argv or "fetch" in argv:
            seen.append(argv)
            return left.pop(0) if left else (0, SHA, "")
        return 0, SHA, ""

    return Builder(runner=run), seen


@pytest.mark.parametrize("scheme", ["http", "https", "git"])
def test_a_name_that_leads_into_the_servers_network_is_refused(scheme):
    builder, seen = git()
    address = f"{scheme}://inside.example.com:6379/acme/shop"
    assert asyncio.run(builder.readable(address)).reason == "not_public"
    for commit in ("", SHA):
        with pytest.raises(BuildError) as refused:
            asyncio.run(builder.clone(address, "main", "/d", commit=commit))
        assert (refused.value.message, refused.value.code) == (NOT_PUBLIC, 422)
    assert not seen


@pytest.mark.parametrize(("address", "found", "pin"), [
    ("https://Git.example.com/a/b", "140.82.121.4", "git.example.com:443:140.82.121.4"),
    ("http://git.example.com/a/b", "140.82.121.4", "git.example.com:80:140.82.121.4"),
    ("https://me:word@git.example.com:8443/a/b", "2606:50c0::153", "git.example.com:8443:[2606:50c0::153]"),
])
def test_git_is_told_where_the_name_leads(monkeypatch, address, found, pin):
    leads_to(monkeypatch, found)
    builder, seen = git()
    assert asyncio.run(builder.readable(address)).ok
    asyncio.run(builder.clone(address, "main", "/d"))
    asyncio.run(builder.clone(address, "main", "/d", commit=SHA))
    assert len(seen) == 3
    for argv in seen:
        # Options of git itself, so they come before its command.
        assert argv[:5] == ["git", "-c", "http.followRedirects=false", "-c", f"http.curloptResolve={pin}"]
        assert address in argv


def test_an_address_without_a_name_has_nothing_to_look_up(monkeypatch):
    leads_to(monkeypatch, "2606:50c0::153")
    builder, seen = git()
    assert asyncio.run(builder.readable("https://[2606:50c0::153]/a/b")).ok
    assert "http.followRedirects=false" in seen[0] and not [part for part in seen[0] if "curloptResolve" in part]


def test_the_git_protocol_goes_to_the_address_itself():
    """It has no option for where a name leads."""
    builder, seen = git()
    assert asyncio.run(builder.readable("git://git.example.com:9418/a/b")).ok
    assert "git://140.82.121.4:9418/a/b" in seen[0]


@pytest.mark.parametrize("address", ["https://github.com/a/b", "https://www.github.com/a/b", "https://gitlab.com/a/b"])
def test_the_big_hosts_are_read_as_before(address):
    """They are public, and send on only to repositories of their own that were renamed."""
    builder, seen = git()
    assert asyncio.run(builder.readable(address)).ok
    assert seen == [["git", "ls-remote", "--heads", "--", address]]


@pytest.mark.parametrize("address", [
    "https://git.example.com\\@inside.example.com/a/b", "https://a@git.example.com@inside.example.com/a/b",
    "https://inside%2eexample.com/a/b", "https://git.example.com:99999999/a/b", "https:///a/b",
])
def test_an_address_that_could_mean_two_hosts_is_refused(address):
    builder, seen = git()
    for work in (builder.readable(address), builder.clone(address, "main", "/d")):
        with pytest.raises(BuildError) as refused:
            asyncio.run(work)
        assert (refused.value.message, refused.value.code) == ("That isn't the address of a Git repository.", 422)
    assert not seen


@pytest.mark.parametrize(("typed", "whole"), [
    ("http://git.example.com/a/b", "https://git.example.com/a/b.git"),
    ("https://me:word@git.example.com/a/b/", "https://me:word@git.example.com/a/b.git"),
    ("http://git.example.com:8080/a/b", "http://git.example.com:8080/a/b.git"),
    ("http://git.example.com/a/b.git", "https://git.example.com/a/b.git"),
])
def test_the_whole_address_is_tried_when_the_host_sends_on(typed, whole):
    """As GitLab does for an address without .git, and many hosts for one without https."""
    builder, seen = git((128, "", MOVED))
    assert asyncio.run(builder.readable(typed)).ok
    assert [argv[-1] for argv in seen] == [typed, whole]
    builder, seen = git((128, "", MOVED))
    assert asyncio.run(builder.clone(typed, "main", "/d")) == SHA
    assert [argv[-2] for argv in seen] == [typed, whole]


def test_a_host_that_sends_on_elsewhere_is_said_so():
    builder, seen = git(*[(128, "", MOVED)] * 4)
    assert asyncio.run(builder.readable("https://git.example.com/a/b")).reason == "moved"
    with pytest.raises(BuildError) as failed:
        asyncio.run(builder.clone("https://git.example.com/a/b", "main", "/d"))
    assert failed.value.message.startswith(f"{SENT_ON} (")
    assert len(seen) == 4


# ── With the real git ──────────────────────────────────────────────────────


@pytest.fixture
def servers():
    """A Git host, and a service of the server that nobody may reach through the panel."""

    def start(answer):
        class Handler(BaseHTTPRequestHandler):
            asked: list[str] = []

            def do_GET(self):
                self.asked.append(f"{self.headers['Host']}{self.path.split('?')[0]}")
                to = answer(self.path)
                self.send_response(302 if to else 200)
                if to:
                    self.send_header("Location", to)
                self.end_headers()
                self.wfile.write(b"" if to else f"{SHA}\trefs/heads/main\n".encode())

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        started.append(server)
        return server.server_port, Handler.asked

    started: list[ThreadingHTTPServer] = []
    inner = start(lambda path: "")

    def host(path: str) -> str:
        if path.startswith("/away"):
            return f"http://127.0.0.1:{inner[0]}{path}"
        return path.replace("/shop/", "/shop.git/") if "/shop/" in path else ""

    yield start(host), inner
    for server in started:
        server.shutdown()
        server.server_close()


def test_the_real_git_goes_only_where_it_may(servers, monkeypatch):
    (port, asked), (_, inside) = servers
    leads_to(monkeypatch, "127.0.0.1")
    here = f"http://git.example.com:{port}"
    # No name server knows this name, so git went where it was told.
    assert asyncio.run(Builder().readable(f"{here}/acme/blog")).ok
    assert asked[0] == f"git.example.com:{port}/acme/blog/info/refs"
    assert asyncio.run(Builder().readable(f"{here}/acme/shop")).ok
    assert asyncio.run(Builder().readable(f"{here}/away/blog")).reason == "moved"
    assert inside == []


def test_the_real_git_isnt_even_started_for_the_server_itself(servers, monkeypatch):
    _, (port, inside) = servers
    monkeypatch.setattr(git_web, "public_address", public_address)
    for host in ("127.0.0.1", "localhost", "127.1", "2130706433", "[::1]"):
        assert asyncio.run(Builder().readable(f"http://{host}:{port}/private.git")).reason == "not_public"
    assert inside == []
