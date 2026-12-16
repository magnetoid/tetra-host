import asyncio
import base64

import pytest

from app.services.builder import Builder, BuildError, BuildOptions, is_git_address


def make_runner(record, *, has_dockerfile=True, sha="abcdef1234567890"):
    async def runner(argv, cwd):
        record.append(argv)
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
    assert any(a[:4] == ["git", "clone", "--depth", "1"] for a in rec)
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
    assert fetch[1:3] == [
        "-c", f"http.https://github.com/.extraHeader=Authorization: Basic {ENCODED}",
    ]
    assert "https://github.com/x/y" in fetch
    assert not [part for part in fetch if TOKEN in part]
    assert not [part for argv in others for part in argv if TOKEN in part or ENCODED in part]


@pytest.mark.parametrize("commit", ["", COMMIT])
def test_without_panel_access_the_token_is_not_used(commit):
    fetch, others = fetched(commit=commit)
    assert "https://github.com/x/y" in fetch
    for argv in [fetch, *others]:
        assert not [part for part in argv if TOKEN in part or ENCODED in part or "extraHeader" in part]


@pytest.mark.parametrize(
    "url", ["https://github.com.evil.example/x/y", "http://github.com/x/y", "https://gitlab.com/x/y",
            "https://me:mine@github.com/x/y"],
)
def test_the_token_is_for_github_only(url):
    fetch, _ = fetched(url, panel_access=True)
    assert "-c" not in fetch


def _failing(message: str):
    async def runner(argv, cwd):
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
    assert "GITHUB_TOKEN" not in str(exc.value)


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
    assert not any(a[:2] == ["git", "clone"] for a in rec)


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


def test_a_refused_token_is_named_as_the_reason():
    with pytest.raises(BuildError) as exc:
        asyncio.run(
            Builder(runner=_failing(ASKS), github_token=TOKEN).build_from_git(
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
