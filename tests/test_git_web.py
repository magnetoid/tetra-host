"""Over https git reads only from the address that was checked, and doesn't follow the host elsewhere."""

import asyncio
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.services import git_web
from app.services.builder import Builder, BuildError
from app.services.public_address import NoSuchName, NotPublic, public_addresses

SHA = "0123456789abcdef0123456789abcdef01234567"
NOT_PUBLIC = "This Git host isn't reachable from the internet, so the panel doesn't connect to it."
SENT_ON = "The Git host sends this address on to a page that isn't a repository. Check the address."
MOVED = "fatal: unable to access 'x': The requested URL returned error: 301"


def leads_to(monkeypatch, *addresses):
    async def look(host):
        if host.startswith("inside"):
            raise NotPublic(host)
        return list(addresses)

    monkeypatch.setattr(git_web, "public_addresses", look)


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
    # All of them: git goes on to the next one when the first doesn't answer.
    ("https://git.example.com/a/b", "140.82.121.4 2606:50c0::153", "git.example.com:443:140.82.121.4,[2606:50c0::153]"),
])
def test_git_is_told_where_the_name_leads(monkeypatch, address, found, pin):
    leads_to(monkeypatch, *found.split())
    builder, seen = git()
    assert asyncio.run(builder.readable(address)).ok
    asyncio.run(builder.clone(address, "main", "/d"))
    asyncio.run(builder.clone(address, "main", "/d", commit=SHA))
    assert len(seen) == 3
    for argv in seen:
        # Options of git itself, so they come before its command.
        assert argv[:5] == ["git", "-c", "http.followRedirects=false", "-c", f"http.curloptResolve={pin}"]
        assert address in argv


@pytest.mark.parametrize("number", ["2606:50c0::153", "2606:50c0:0:0:0:0:0:153"])
def test_an_address_without_a_name_has_nothing_to_look_up(monkeypatch, number):
    leads_to(monkeypatch, "2606:50c0::153")
    builder, seen = git()
    assert asyncio.run(builder.readable(f"https://[{number}]/a/b")).ok
    assert "http.followRedirects=false" in seen[0] and not [part for part in seen[0] if "curloptResolve" in part]


def test_the_git_protocol_goes_to_the_address_itself():
    """It has no option for where a name leads. A server with many names still hears which one is meant."""
    seen = []

    async def run(argv, cwd, env=None):
        seen.append((argv[-1], env))
        return 0, "", ""

    assert asyncio.run(Builder(runner=run).readable("git://git.example.com:9418/a/b")).ok
    assert seen == [("git://140.82.121.4:9418/a/b", {"GIT_OVERRIDE_VIRTUAL_HOST": "git.example.com:9418"})]


@pytest.mark.parametrize("address", ["https://github.com/a/b", "https://www.github.com/a/b", "https://gitlab.com/a/b"])
def test_the_big_hosts_need_no_look_up(address):
    builder, seen = git()
    assert asyncio.run(builder.readable(address)).ok
    assert seen == [["git", "-c", "http.followRedirects=false", "ls-remote", "--heads", "--", address]]


@pytest.mark.parametrize("address", [
    "https://git.example.com\\@inside.example.com/a/b", "https://a@git.example.com@inside.example.com/a/b",
    "https://inside%2eexample.com/a/b", "https://git.example.com:99999999/a/b", "https:///a/b",
    # For this protocol git looks for a host in the path as well.
    "git://git.example.com/x@[inside.example.com]:6379/b", "git://git.example.com/x%40%5Binside.example.com%5D%3A6379/b",
    "git://me@git.example.com/a/b",
])
def test_an_address_that_could_mean_two_hosts_is_refused(address):
    builder, seen = git()
    for work in (builder.readable(address), builder.clone(address, "main", "/d")):
        with pytest.raises(BuildError) as refused:
            asyncio.run(work)
        assert (refused.value.message, refused.value.code) == ("That isn't the address of a Git repository.", 422)
    assert not seen


def sends_on(*to):
    """A host that sends on to each of these in turn. With nothing, to a repository."""
    seen, left = [], list(to)

    async def run(argv, cwd, env=None):
        if not {"ls-remote", "clone", "fetch"} & set(argv):
            return 0, SHA, ""
        if "GIT_TRACE_CURL" in (env or {}):
            return 128, "", f"12:00:00.1 http.c:845  <= Recv header: location: {left.pop(0)}\n12:00:00.1 http.c:845  <= Recv header:\n{MOVED}"
        seen.append(argv)
        return (128, "", MOVED) if left else (0, SHA, "")

    return Builder(runner=run), seen


ASKED = "/info/refs?service=git-upload-pack"


@pytest.mark.parametrize(("typed", "to", "read"), [
    ("https://git.example.com/a/b", f"https://git.example.com/a/b.git{ASKED}", "https://git.example.com/a/b.git"),
    ("http://git.example.com/a/b", f"https://git.example.com/a/b{ASKED}", "https://git.example.com/a/b"),
    ("http://git.example.com/a/b/", f"/a/b.git{ASKED}", "http://git.example.com/a/b.git"),
    ("https://github.com/old/name", f"https://github.com/new/name{ASKED}", "https://github.com/new/name"),
    ("https://git.example.com/a/b", f"https://code.example.org/a/b.git{ASKED}", "https://code.example.org/a/b.git"),
    # A password in an old address is for this host alone, and never goes over http after https.
    ("https://me:word@git.example.com/a", f"https://git.example.com/b{ASKED}", "https://me:word@git.example.com/b"),
    ("https://me:word@git.example.com/a", f"/b{ASKED}", "https://me:word@git.example.com/b"),
    ("https://me:word@git.example.com/a", f"https://code.example.org/b{ASKED}", "https://code.example.org/b"),
    ("https://me:word@git.example.com/a", f"http://git.example.com/b{ASKED}", "http://git.example.com/b"),
])
def test_where_a_host_sends_on_to_is_read_like_an_address_that_was_typed(typed, to, read):
    builder, seen = sends_on(to)
    assert asyncio.run(builder.readable(typed)).ok
    builder, more = sends_on(to)
    assert asyncio.run(builder.clone(typed, "main", "/d")) == SHA
    assert [argv[-1] for argv in seen] == [argv[-2] for argv in more] == [typed, read]
    assert all("http.followRedirects=false" in argv for argv in [*seen, *more])


@pytest.mark.parametrize("typed", [
    # A project there can have a link that leads wherever its owner says.
    "https://gitlab.com/api/v4/projects/1/releases/v1/downloads/x", "https://git.example.com/a/b",
])
@pytest.mark.parametrize("inner", ["10.0.0.5:3000", "127.0.0.1", "[::1]:8080"])
def test_nobody_is_sent_on_into_the_servers_network(monkeypatch, typed, inner):
    async def look(host):
        return ["140.82.121.4"] if host == "git.example.com" else await public_addresses(host)

    monkeypatch.setattr(git_web, "public_addresses", look)
    builder, seen = sends_on(f"http://{inner}/acme/private.git{ASKED}")
    assert asyncio.run(builder.readable(typed)).reason == "not_public"
    builder, more = sends_on(f"http://{inner}/acme/private.git{ASKED}")
    with pytest.raises(BuildError) as refused:
        asyncio.run(builder.clone(typed, "main", "/d"))
    assert refused.value.message == NOT_PUBLIC
    assert len(seen) == len(more) == 1


@pytest.mark.parametrize("to", ["https://git.example.com/login?next=/a/b", "ftp://git.example.com/a/info/refs", "",
    f"git://git.example.com/a/b{ASKED}", f"http://[oops/a/b{ASKED}", f"http://[foo]/a/b{ASKED}", f"//git\u2100.example.com/a{ASKED}",
])
def test_a_host_that_sends_on_to_no_repository_is_said_so(to):
    builder, seen = sends_on(to)
    assert asyncio.run(builder.readable("https://git.example.com/a/b")).reason == "moved"
    builder, more = sends_on(to)
    with pytest.raises(BuildError) as failed:
        asyncio.run(builder.clone("https://git.example.com/a/b", "main", "/d"))
    assert failed.value.message.startswith(f"{SENT_ON} (")
    assert len(seen) == len(more) == 1


def test_a_long_address_is_sent_on_like_a_short_one():
    """What git says of it ends with the answer of the host."""
    groups = "/".join(f"group-{n:03}" for n in range(45))
    typed, there = f"https://git.example.com/{groups}/shop", f"https://git.example.com/{groups}/shop.git"
    seen = []

    async def run(argv, cwd, env=None):
        if not {"ls-remote", "clone"} & set(argv):
            return 0, SHA, ""
        said = f"Cloning into '/d'...\nfatal: unable to access '{typed}/': The requested URL returned error: 301"
        if "GIT_TRACE_CURL" in (env or {}):
            return 128, "", f"12:00:00.1 http.c:845  <= Recv header: Location: {there}{ASKED}\n{said}"
        seen.append(argv)
        return (128, "", said) if typed in argv else (0, SHA, "")

    assert asyncio.run(Builder(runner=run).clone(typed, "main", "/d")) == SHA
    assert len(seen) == 2


def test_a_host_that_sends_round_in_circles_ends():
    builder, seen = sends_on(*[f"https://git.example.com/a/b{ASKED}"] * 50)
    assert asyncio.run(builder.readable("https://git.example.com/a/b")).reason == "moved"
    assert len(seen) == 4


def test_a_name_that_cant_be_looked_up_is_no_refusal(monkeypatch):
    async def look(host):
        raise NoSuchName(host)

    monkeypatch.setattr(git_web, "public_addresses", look)
    builder, seen = git()
    assert asyncio.run(builder.readable("https://git.example.com/a/b")).reason == "no_answer"
    with pytest.raises(BuildError) as failed:
        asyncio.run(builder.clone("https://git.example.com/a/b", "main", "/d"))
    assert failed.value.message == (
        "The name git.example.com couldn't be looked up. Check the repository's address, or try again in a moment."
    )
    assert not seen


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
        if path.startswith("/closed"):
            return "/login"
        return path.replace("/shop/", "/shop.git/") if "/shop/" in path else ""

    yield start(host), inner
    for server in started:
        server.shutdown()
        server.server_close()


def test_the_real_git_goes_only_where_it_may(servers, monkeypatch):
    (port, asked), (_, inside) = servers

    async def look(host):
        return ["127.0.0.1"] if host == "git.example.com" else await public_addresses(host)

    monkeypatch.setattr(git_web, "public_addresses", look)
    here = f"http://git.example.com:{port}"
    # No name server knows this name, so git went where it was told.
    assert asyncio.run(Builder().readable(f"{here}/acme/blog")).ok
    assert asked[0] == f"git.example.com:{port}/acme/blog/info/refs"
    assert asyncio.run(Builder().readable(f"{here}/acme/shop")).ok
    assert f"git.example.com:{port}/acme/shop.git/info/refs" in asked
    assert asyncio.run(Builder().readable(f"{here}/closed/blog")).reason == "moved"
    assert asyncio.run(Builder().readable(f"{here}/away/blog")).reason == "not_public"
    assert inside == []


def test_the_real_git_isnt_even_started_for_the_server_itself(servers, monkeypatch):
    _, (port, inside) = servers
    monkeypatch.setattr(git_web, "public_addresses", public_addresses)
    for host in ("127.0.0.1", "localhost", "127.1", "2130706433", "[::1]"):
        assert asyncio.run(Builder().readable(f"http://{host}:{port}/private.git")).reason == "not_public"
    assert inside == []
