import asyncio
import base64
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.services.builder import (
    Builder,
    BuildError,
    BuildOptions,
    _default_runner,
    _default_stream_runner,
    is_git_address,
)


def make_runner(record, *, has_dockerfile=True, sha="abcdef1234567890"):
    async def runner(argv, cwd, env=None):
        record.append(argv)
        if env:
            record.append(["env", *(f"{name}={value}" for name, value in env.items())])
        if argv[:2] == ["test", "-f"]:
            return (0 if has_dockerfile else 1, "", "")
        if "rev-parse" in argv:
            return (0, sha + "\n", "")
        return (0, "", "")

    return runner


def test_build_uses_dockerfile_when_present():
    rec: list[list[str]] = []
    result = asyncio.run(Builder(runner=make_runner(rec, has_dockerfile=True)).build("/src", "img:1"))
    assert result.builder == "dockerfile"
    assert ["docker", "build", "-t", "img:1", "/src"] in rec


def test_build_falls_back_to_nixpacks():
    rec: list[list[str]] = []
    result = asyncio.run(Builder(runner=make_runner(rec, has_dockerfile=False)).build("/src", "img:1"))
    assert result.builder == "nixpacks"
    assert any(a[:2] == ["nixpacks", "build"] for a in rec)


def test_build_from_git_tags_with_commit_sha():
    rec: list[list[str]] = []
    builder = Builder(runner=make_runner(rec, has_dockerfile=True, sha="abcdef1234567890"))
    result = asyncio.run(builder.build_from_git("https://github.com/x/y", "main", project="myapp"))
    assert result.image == "tetra-myapp:abcdef123456"  # sha[:12]
    assert result.commit == "abcdef1234567890"
    assert any(a[0] == "git" and "clone --depth 1" in " ".join(a) for a in rec)
    assert any(a[:2] == ["docker", "build"] for a in rec)


def test_detect_port_reads_first_expose():
    async def runner(argv, cwd):
        if "inspect" in argv:
            return (0, '{"3000/tcp":{}}', "")
        return (0, "", "")

    assert asyncio.run(Builder(runner=runner).detect_port("img:1")) == 3000


def test_build_streams_output_lines_to_sink():
    """When on_line is given, the build step forwards each output line live."""
    rec: list[list[str]] = []

    async def stream_runner(argv, cwd, sink):
        for line in ["Step 1/3 : FROM python", "Step 2/3 : COPY .", "Successfully built abc"]:
            await sink(line)
        return 0, "\n".join(["Step 1/3 : FROM python", "Step 2/3 : COPY .", "Successfully built abc"])

    seen: list[str] = []

    async def on_line(line):
        seen.append(line)

    builder = Builder(runner=make_runner(rec, has_dockerfile=True), stream_runner=stream_runner)
    asyncio.run(builder.build("/src", "img:1", on_line=on_line))
    assert seen == ["Step 1/3 : FROM python", "Step 2/3 : COPY .", "Successfully built abc"]


def test_build_raises_on_nonzero_exit():
    async def runner(argv, cwd):
        if argv[:2] == ["test", "-f"]:
            return (1, "", "")  # no Dockerfile -> nixpacks path
        return (1, "", "kaboom")

    with pytest.raises(BuildError) as exc:
        asyncio.run(Builder(runner=runner).build("/src", "img:1"))
    assert "kaboom" in str(exc.value)
    assert exc.value.code == 502


# ── The panel's own access to GitHub ───────────────────────────────────────

TOKEN = "ghp_secret"
ENCODED = base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def fetched(url: str = "https://github.com/x/y", **more) -> tuple[list[str], list[list[str]]]:
    """The command that fetches the code, and all the others."""
    rec: list[list[str]] = []
    builder = Builder(runner=make_runner(rec, sha=COMMIT), github_token=TOKEN)
    asyncio.run(builder.build_from_git(url, "main", project="p", **more))
    (fetch,) = [argv for argv in rec if "clone" in argv or "fetch" in argv]
    return fetch, [argv for argv in rec if argv is not fetch]


@pytest.mark.parametrize("commit", ["", COMMIT])
def test_panel_access_never_gets_into_the_folder(commit):
    """``git clone`` saves the address it was given, and the folder goes into the app's image.
    An option before the command is for this one command only."""
    fetch, others = fetched(commit=commit, panel_access=True)
    assert "https://github.com/x/y" in fetch
    # Other accounts on the server can read a command, but not its variables.
    assert not [part for part in fetch if TOKEN in part or ENCODED in part]
    given = [argv for argv in others if any(TOKEN in part or ENCODED in part for part in argv)]
    assert [argv[0] for argv in given] == ["env"]


@pytest.mark.parametrize("commit", ["", COMMIT])
def test_without_panel_access_the_token_is_not_used(commit):
    fetch, others = fetched(commit=commit)
    assert "https://github.com/x/y" in fetch
    for argv in [fetch, *others]:
        assert not [part for part in argv if TOKEN in part or ENCODED in part or "credential" in part]


@pytest.mark.parametrize(
    "url", ["https://github.com.evil.example/x/y", "http://github.com/x/y", "https://gitlab.com/x/y",
            "https://me:mine@github.com/x/y"],
)
def test_the_token_is_for_github_only(url):
    fetch, others = fetched(url, panel_access=True)
    for argv in [fetch, *others]:
        assert not [part for part in argv if TOKEN in part or "credential" in part]


class _GitHub(BaseHTTPRequestHandler):
    """Like GitHub, it refuses a wrong token for a public repository too."""

    asked: list[tuple[str, str]] = []

    def do_GET(self):
        sent = self.headers.get("Authorization", "")
        self.asked.append((self.path.split("/")[1], sent))
        right = sent == f"Basic {ENCODED}"
        if right or (not sent and self.path.startswith("/public/")):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(f"{COMMIT}\trefs/heads/main\n".encode())
        else:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="GitHub"')
            self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def github(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _GitHub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}/"
    monkeypatch.setattr("app.services.builder._GITHUB", address)
    monkeypatch.setattr(_GitHub, "asked", [])
    yield address
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize(
    ("repository", "token", "panel_access", "readable"),
    [
        ("public/blog", TOKEN, True, True),
        ("public/blog", "an-expired-token", True, True),
        ("private/shop", TOKEN, True, True),
        ("private/shop", "an-expired-token", True, False),
        ("private/shop", TOKEN, False, False),
    ],
)
def test_git_offers_the_token_when_github_asks(github, repository, token, panel_access, readable):
    url = f"{github}{repository}"
    git, env = Builder(github_token=token)._git_for(url, panel_access)
    code, out, err = asyncio.run(_default_runner([*git, "ls-remote", url], None, env))
    assert (code == 0, COMMIT in out) == (readable, readable), err
    assert token not in err
    if repository.startswith("public"):
        assert not [sent for _, sent in _GitHub.asked if sent]


def _failing(message: str):
    async def runner(argv, cwd, env=None):
        return (128, "", message) if "clone" in argv else (0, "", "")

    return runner


ASKS = "fatal: could not read Username for 'https://github.com': No such device or address"


def test_private_repository_without_a_token_on_the_server():
    with pytest.raises(BuildError) as exc:
        asyncio.run(
            Builder(runner=_failing(ASKS)).build_from_git(
                "https://github.com/x/y", "main", project="p", panel_access=True
            )
        )
    assert "private repository" in str(exc.value).lower()
    assert "GITHUB_TOKEN" in str(exc.value)


@pytest.mark.parametrize("token", ["", TOKEN])
def test_private_repository_of_a_customer(token):
    """A customer can't set anything on the server, and needn't know how it is set up."""
    with pytest.raises(BuildError) as exc:
        asyncio.run(
            Builder(runner=_failing(ASKS), github_token=token).build_from_git(
                "https://github.com/x/y", "main", project="p"
            )
        )
    assert "This repository is private, or its address is wrong." in str(exc.value)
    assert "A private one needs a deploy key, in the app's Git settings." in str(exc.value)
    assert "GITHUB_TOKEN" not in str(exc.value)


@pytest.mark.parametrize("panel_access", [False, True])
@pytest.mark.parametrize("host", ["gitlab.example", "github.com"])
def test_a_refused_login_in_the_address(host, panel_access):
    answer = f"remote: HTTP Basic: Access denied\nfatal: Authentication failed for 'https://{host}/x.git/'"
    with pytest.raises(BuildError) as exc:
        asyncio.run(
            Builder(runner=_failing(answer), github_token=TOKEN).build_from_git(
                f"https://bob:old-word@{host}/x.git", "main", project="p", panel_access=panel_access
            )
        )
    assert "The user name or password in the repository's address was refused." in str(exc.value)
    assert "old-word" not in str(exc.value)


def test_clone_scrubs_token_from_errors():
    runner = _failing(f"fatal: {TOKEN} Authorization: Basic {ENCODED} refused")
    with pytest.raises(BuildError) as exc:
        asyncio.run(
            Builder(runner=runner, github_token=TOKEN).build_from_git(
                "https://github.com/x/y", "main", project="p", panel_access=True
            )
        )
    assert TOKEN not in str(exc.value)
    assert ENCODED not in str(exc.value)


def test_a_long_failure_keeps_its_start_and_its_end_and_no_part_of_the_token():
    for shift in range(0, 60, 3):
        said = f"fatal: first{'x' * (470 + shift)}{TOKEN}{'y' * 900}{TOKEN}{'z' * (170 + shift)} last"
        with pytest.raises(BuildError) as exc:
            asyncio.run(Builder(runner=_failing(said), github_token=TOKEN).clone("https://github.com/x/y", "main", "/d"))
        assert "fatal: first" in str(exc.value) and "last" in str(exc.value) and len(str(exc.value)) < 900
        assert "ghp" not in str(exc.value) and "secret" not in str(exc.value)


# ── Exact commits, names, folders and commands ─────────────────────────────

def test_build_of_one_exact_commit():
    rec: list[list[str]] = []
    builder = Builder(runner=make_runner(rec, sha=COMMIT))
    result = asyncio.run(
        builder.build_from_git("https://github.com/x/y", "main", project="p", commit=COMMIT)
    )
    assert result.commit == COMMIT
    fetch = next(a for a in rec if "fetch" in a)
    assert fetch[-2:] == ["https://github.com/x/y", COMMIT]
    assert not any(a[0] == "git" and "clone" in a for a in rec)


@pytest.mark.parametrize("commit", ["abc", "--upload-pack=x", "main"])
def test_only_a_whole_commit_id_is_fetched(commit):
    with pytest.raises(BuildError) as exc:
        asyncio.run(
            Builder(runner=make_runner([])).build_from_git("https://g/x", "main", project="p", commit=commit)
        )
    assert exc.value.code == 422


def test_the_commit_is_reported_before_the_build():
    rec: list[list[str]] = []
    plain = make_runner(rec)
    seen: list[tuple] = []

    async def runner(argv, cwd):
        if "log" in argv:
            rec.append(argv)
            return (0, "Ada Lind\x00Menu as a list", "")
        return await plain(argv, cwd)

    async def on_source(source):
        seen.append((source.commit, source.author, source.message))
        assert not any(a[:2] == ["docker", "build"] for a in rec)

    result = asyncio.run(
        Builder(runner=runner).build_from_git("https://g/x", "main", project="p", on_source=on_source)
    )
    assert seen == [("abcdef1234567890", "Ada Lind", "Menu as a list")]
    assert result.image == "tetra-p:abcdef123456"


def test_folder_and_commands(tmp_path):
    rec: list[list[str]] = []
    builder = Builder(runner=make_runner(rec, has_dockerfile=False), workdir=str(tmp_path))
    (tmp_path / "p" / "apps" / "web").mkdir(parents=True)
    options = BuildOptions(folder="apps/web", build_command="pnpm build", start_command="-x start")
    asyncio.run(builder.build_from_git("https://g/x", "main", project="p", options=options))
    build = next(a for a in rec if a[:2] == ["nixpacks", "build"])
    assert build[2] == f"{tmp_path}/p/apps/web"
    assert "--build-cmd=pnpm build" in build and "--start-cmd=-x start" in build


def test_commands_are_not_silently_ignored_with_a_dockerfile():
    lines: list[str] = []

    async def on_line(line):
        lines.append(line)

    async def stream(argv, cwd, sink):
        return 0, ""

    options = BuildOptions(start_command="pnpm start")
    asyncio.run(
        Builder(runner=make_runner([]), stream_runner=stream).build("/src", "i", on_line=on_line, options=options)
    )
    assert any("Dockerfile" in line and "start command" in line for line in lines)


def test_a_folder_that_leads_out_of_the_repository_is_refused(tmp_path):
    rec: list[list[str]] = []
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "out").symlink_to("/etc")
    for folder in ("out", "../other", "missing"):
        with pytest.raises(BuildError) as exc:
            asyncio.run(
                Builder(runner=make_runner(rec), workdir=str(tmp_path)).build_from_git(
                    "https://g/x", "main", project="p", options=BuildOptions(folder=folder)
                )
            )
        assert folder in str(exc.value)
    assert not any(a[:2] == ["docker", "build"] for a in rec)


@pytest.mark.parametrize("commit", ["", "1" * 40])
def test_an_address_never_becomes_an_option_of_git(tmp_path, commit):
    """Git runs what ``--upload-pack`` names."""
    mark = tmp_path / "ran"
    builder = Builder(workdir=str(tmp_path / "work"))
    with pytest.raises(BuildError) as refused:
        asyncio.run(builder.clone(f"--upload-pack=touch {mark};", "main", str(tmp_path / "src"), commit=commit))
    assert refused.value.code == 422
    assert not mark.exists()


@pytest.mark.parametrize("commit", ["", "1" * 40])
def test_options_end_before_the_address(commit):
    calls = []

    async def runner(argv, cwd):
        calls.append(argv)
        return 0, "1" * 40, ""

    asyncio.run(Builder(runner=runner).clone("https://git.example/a/b", "main", "/w", commit=commit))
    command = next(c for c in calls if "https://git.example/a/b" in c)
    assert command[command.index("https://git.example/a/b") - 1] == "--"


@pytest.mark.parametrize(
    ("address", "fine"),
    [
        ("https://github.com/acme/shop.git", True), ("http://git.example:3000/a/b", True),
        ("https://someone:word@git.example/a/b", True), ("ssh://git@git.example/a/b", True),
        ("git@github.com:acme/shop.git", True), ("git://git.example/a/b", True),
        ("-x", False), ("", False), ("/etc", False), ("../x", False), ("file:///etc", False),
        ("ext::sh -c id", False), ("ssh://-oProxyCommand=id/x", False), ("https://git.example/a b", False),
        ("git@-x:a", False), ("https://git.example/a\n--x", False),
    ],
)
def test_which_addresses_git_gets(address, fine):
    assert is_git_address(address) is fine


# ── Links out of the repository ────────────────────────────────────────────


def _build_repo(tmp_path, links: dict[str, str], *, dockerfile: bool) -> list[list[str]]:
    """Build a repository with these links. A file of the server lies beside it."""
    (tmp_path / "server.env").write_text("APP_SECRET=x")
    rec: list[list[str]] = []
    plain = make_runner(rec, has_dockerfile=dockerfile)

    async def runner(argv, cwd):
        if "clone" in argv:
            repo = tmp_path / "p"
            (repo / "web").mkdir(parents=True)
            (repo / "web" / "app.js").write_text("")
            for name, target in links.items():
                (repo / name).symlink_to(target)
        return await plain(argv, cwd)

    asyncio.run(
        Builder(runner=runner, workdir=str(tmp_path)).build_from_git("https://g/x", "main", project="p")
    )
    return rec


@pytest.mark.parametrize("target", ["../server.env", "/proc/self/environ", "/etc", "../../nothing"])
@pytest.mark.parametrize("name", ["nixpacks.toml", "web/Procfile"])
def test_nixpacks_does_not_read_files_of_the_server(tmp_path, name, target):
    """Nixpacks runs on the server as the panel's user, and follows links."""
    if name.startswith("web/") and target.startswith(".."):
        target = f"../{target}"
    with pytest.raises(BuildError) as exc:
        _build_repo(tmp_path, {name: target}, dockerfile=False)
    assert str(exc.value) == f"'{name}' is a link to a file outside this repository."
    assert exc.value.code == 422


def test_links_inside_the_repository_are_fine(tmp_path):
    rec = _build_repo(tmp_path, {"latest": "web", "main.js": "web/app.js"}, dockerfile=False)
    assert any(argv[0] == "nixpacks" for argv in rec)


def test_other_links_do_not_stop_a_dockerfile(tmp_path):
    """Docker leaves other links as they are: they point into the image."""
    _build_repo(tmp_path, {"localtime": "/etc/localtime"}, dockerfile=True)


@pytest.mark.parametrize("name", ["Dockerfile", ".dockerignore"])
def test_a_dockerfile_outside_is_refused(tmp_path, name):
    with pytest.raises(BuildError, match="outside this repository"):
        _build_repo(tmp_path, {name: "../server.env"}, dockerfile=True)


REFUSED = """remote: Invalid username or token. Password authentication is not supported for Git operations.
fatal: Authentication failed for 'https://github.com/x/y/'"""


@pytest.mark.parametrize("answer", [ASKS, REFUSED])
def test_a_refused_token_is_named_as_the_reason(answer):
    with pytest.raises(BuildError) as exc:
        asyncio.run(
            Builder(runner=_failing(answer), github_token=TOKEN).build_from_git(
                "https://github.com/x/y", "main", project="p", panel_access=True
            )
        )
    assert "GitHub didn't accept the panel's GITHUB_TOKEN" in str(exc.value)


def test_build_output_never_shows_the_token():
    async def stream_runner(argv, cwd, sink):
        await sink(f"fetching with {TOKEN} or {ENCODED}")
        return 0, ""

    seen: list[str] = []

    async def on_line(line):
        seen.append(line)

    builder = Builder(runner=make_runner([]), stream_runner=stream_runner, github_token=TOKEN)
    asyncio.run(builder.build("/src", "img:1", on_line=on_line))
    assert seen == ["fetching with *** or ***"]


# ── The port ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("exposed", "wanted", "port"),
    [
        # Docker lists them sorted as text, as in the image of Caddy.
        (["2019/tcp", "443/tcp", "443/udp", "80/tcp"], [], 80),
        (["443/tcp", "8080/tcp"], [], 8080),
        (["443/tcp", "9000/tcp"], [], 9000),
        (["53/udp", "5000/tcp"], [], 5000),
        (["443/tcp"], [], 443),
        (["5000/tcp"], [3000], 5000),
        (["80/tcp", "8080/tcp", "9000/tcp"], [9000, 8080], 9000),
        (["80/tcp", "8080/tcp", "9000/tcp"], [3000, 8080], 8080),
        ([], [3000], 0),
        # Caddy's own admin port answers only inside. The panel once took it for the app's, and saved it.
        (["2019/tcp", "443/tcp", "80/tcp"], [2019], 80),
        (["2019/tcp"], [], 2019),
    ],
)
def test_which_of_several_ports(exposed, wanted, port):
    async def runner(argv, cwd):
        return (0, json.dumps({key: {} for key in exposed} or None), "")

    more = {"wanted": wanted} if wanted else {}
    assert asyncio.run(Builder(runner=runner).detect_port("img:1", **more)) == port


# ── Output ─────────────────────────────────────────────────────────────────


def _streamed(script: str, sink) -> tuple[int, str]:
    return asyncio.run(_default_stream_runner([sys.executable, "-c", script], None, sink))


def test_a_very_long_line_doesnt_stop_the_build():
    seen: list[str] = []

    async def sink(line):
        seen.append(line)

    code, out = _streamed("print('é' * 200_000); print('one\\r'); print('end', end='')", sink)
    assert (code, seen[1:]) == (0, ["one", "end"])
    assert seen[0].startswith("ééé") and len(seen[0]) < 5000 and seen[0].endswith("(cut)")
    assert out == "\n".join(seen)


def test_a_build_whose_output_cant_be_kept_is_stopped(tmp_path):
    async def sink(line):
        raise RuntimeError(line)

    script = "import os, time; print(os.getpid(), flush=True); time.sleep(60)"
    with pytest.raises(RuntimeError) as failed:
        _streamed(script, sink)
    with pytest.raises(ProcessLookupError):
        os.kill(int(str(failed.value)), 0)


# ── Build-time variables ───────────────────────────────────────────────────


@pytest.mark.parametrize("dockerfile", [True, False])
def test_the_build_gets_its_variables(dockerfile):
    commands: list[list[str]] = []
    lines: list[str] = []

    async def stream(argv, cwd, sink):
        commands.append(argv)
        return 0, ""

    async def on_line(line):
        lines.append(line)

    builder = Builder(runner=make_runner([], has_dockerfile=dockerfile), stream_runner=stream)
    options = BuildOptions(variables={"NEXT_PUBLIC_API_URL": "https://api.example", "--config": "x"})
    asyncio.run(builder.build("/src", "img:1", on_line=on_line, options=options))
    (command,) = commands
    option = "--build-arg" if dockerfile else "--env"
    # One word, so that a name can't become an option of the command.
    assert f"{option}=NEXT_PUBLIC_API_URL=https://api.example" in command
    assert f"{option}=--config=x" in command and "--config" not in command
    assert not [line for line in lines if "api.example" in line]
