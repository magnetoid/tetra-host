import asyncio
import json

import pytest

from app.services.docker_engine import (
    DockerEngine,
    DockerEngineError,
    Mount,
    Standing,
    _parse_json_objects,
    sanitize_project_name,
)

# Before ``_empty_server`` puts its own in place.
NAMES_IN_USE = DockerEngine.names_in_use
LABELS_OF = DockerEngine.labels_of


def _engine(runner):
    return DockerEngine(runner=runner)


def test_deploy_stack_pipes_compose_and_sanitizes_project():
    calls: list[tuple] = []

    async def runner(argv, stdin, env):
        calls.append((argv, stdin, env))
        return (0, "", "")

    result = asyncio.run(
        _engine(runner).deploy_stack("My WP App!", "services: {}", {"SERVICE_PASSWORD_X": "secret"})
    )
    assert result == {"ok": True, "project": "my-wp-app"}
    argv, stdin, env = calls[0]
    assert argv[:2] == ["docker", "compose"]
    assert "-p" in argv and "my-wp-app" in argv
    assert "up" in argv and "-d" in argv
    assert stdin == "services: {}"
    assert env == {"SERVICE_PASSWORD_X": "secret"}


def test_nonzero_exit_raises_with_stderr():
    async def runner(argv, stdin, env):
        return (1, "", "compose explode")

    with pytest.raises(DockerEngineError) as exc:
        asyncio.run(_engine(runner).version())
    assert "compose explode" in str(exc.value)
    assert exc.value.code == 502  # subprocess exit code goes in the message, not as HTTP status


def test_list_stacks_parses_json_array():
    async def runner(argv, stdin, env):
        return (0, '[{"Name":"wp","Status":"running(2)"}]', "")

    stacks = asyncio.run(_engine(runner).list_stacks())
    assert stacks == [{"Name": "wp", "Status": "running(2)"}]


def test_remove_stack_passes_volumes_flag():
    calls: list[list[str]] = []

    async def runner(argv, stdin, env):
        calls.append(argv)
        return (0, "", "")

    asyncio.run(_engine(runner).remove_stack("blog", volumes=True))
    assert [c[-3:] for c in calls if "down" in c] == [["down", "--remove-orphans", "--volumes"]]


UNNAMED = "dbe23476ca94b7264e8e59e7f01ebb3fe4012da5e0c0deb68d5dec7fc8b3310e"


@pytest.mark.parametrize("volumes, in_use, removed", [(True, False, True), (True, True, True), (False, False, False)])
def test_removing_an_app_with_its_data_takes_unnamed_volumes_along(volumes, in_use, removed):
    """After a second deploy Compose no longer knows that they belong to the app, and keeps them."""
    calls: list[list[str]] = []
    mounts = [
        {"Type": "volume", "Name": UNNAMED, "Destination": "/data"},
        {"Type": "volume", "Name": "someone-elses", "Destination": "/shared"},
        {"Type": "bind", "Source": "/srv", "Destination": "/srv"},
    ]

    async def runner(argv, stdin, env):
        calls.append(argv)
        if "ps" in argv:
            return 0, json.dumps([{"ID": "c1"}]), ""
        if "inspect" in argv:
            return 0, json.dumps([{"Mounts": mounts}]), ""
        if in_use and argv[1:3] == ["volume", "rm"]:
            return 1, "", "volume is in use"
        return 0, "", ""

    assert asyncio.run(_engine(runner).remove_stack("blog", volumes=volumes))["ok"]
    asked = [c for c in calls if c[1:3] == ["volume", "rm"]]
    assert asked == ([["docker", "volume", "rm", UNNAMED]] if removed else [])
    if removed:
        assert calls.index(asked[0]) > next(i for i, c in enumerate(calls) if "down" in c)


def test_parse_json_objects_handles_ndjson_and_blank():
    assert _parse_json_objects('{"Name":"a"}\n{"Name":"b"}') == [{"Name": "a"}, {"Name": "b"}]
    assert _parse_json_objects("") == []
    assert _parse_json_objects("not json") == []


def test_sanitize_project_name():
    assert sanitize_project_name("My WP App!") == "my-wp-app"
    assert sanitize_project_name("  ") == "app"
    assert sanitize_project_name("Already-ok_1") == "already-ok_1"


def test_restart_stack_runs_compose_restart():
    calls: list[list[str]] = []

    async def runner(argv, stdin, env):
        calls.append(argv)
        return (0, "", "")

    assert asyncio.run(_engine(runner).restart_stack("My Blog")) == {
        "ok": True, "project": "my-blog"
    }
    assert calls == [["docker", "compose", "-p", "my-blog", "restart"]]


def test_stack_mounts_lists_volumes_without_host_paths():
    inspect = """[
      {"Config": {"Labels": {"com.docker.compose.service": "wordpress"}},
       "Mounts": [
         {"Type": "volume", "Name": "blog_wp-data", "Source": "/var/lib/docker/volumes/x",
          "Destination": "/var/www/html", "RW": true},
         {"Type": "bind", "Source": "/opt/secret/php.ini",
          "Destination": "/usr/local/etc/php/php.ini", "RW": false}
       ]},
      {"Config": {"Labels": {"com.docker.compose.service": "db"}},
       "Mounts": [{"Type": "volume", "Name": "blog_db", "Destination": "/var/lib/mysql",
                   "RW": true}]}
    ]"""

    async def runner(argv, stdin, env):
        if argv[1:3] == ["compose", "-p"]:
            return (0, '[{"ID": "c1"}, {"ID": "c2"}]', "")
        assert argv[1:] == ["inspect", "c1", "c2"]
        return (0, inspect, "")

    mounts = asyncio.run(_engine(runner).stack_mounts("blog"))
    assert mounts == [
        {"service": "db", "type": "volume", "name": "blog_db",
         "destination": "/var/lib/mysql", "read_only": False},
        {"service": "wordpress", "type": "bind", "name": "",
         "destination": "/usr/local/etc/php/php.ini", "read_only": True},
        {"service": "wordpress", "type": "volume", "name": "blog_wp-data",
         "destination": "/var/www/html", "read_only": False},
    ]
    assert "/opt/secret" not in str(mounts)


def test_stack_mounts_without_containers_skips_inspect():
    async def runner(argv, stdin, env):
        assert "inspect" not in argv
        return (0, "", "")

    assert asyncio.run(_engine(runner).stack_mounts("gone")) == []


def test_pipe_runner_streams_gzip_in_and_out(tmp_path):
    """The real runner: stdout lands gzipped in a file, a gzip file feeds stdin."""
    import gzip as _gzip

    from app.services.docker_engine import _default_pipe_runner

    payload = b"row\n" * 50_000  # larger than one chunk
    src = tmp_path / "in.sql.gz"
    src.write_bytes(_gzip.compress(payload))
    out = tmp_path / "out.sql.gz"

    rc, err = asyncio.run(_default_pipe_runner(["sh", "-c", "cat"], str(src), None))
    assert (rc, err) == (0, "")
    rc, _ = asyncio.run(_default_pipe_runner(["sh", "-c", "printf hello"], None, str(out)))
    assert rc == 0 and _gzip.decompress(out.read_bytes()) == b"hello"
    rc, err = asyncio.run(_default_pipe_runner(["sh", "-c", "echo boom >&2; exit 3"], None, None))
    assert (rc, err.strip()) == (3, "boom")


def test_exec_to_gzip_raises_on_failure():
    async def pipe(argv, stdin_path, stdout_path):
        assert argv[1:8] == ["compose", "-p", "tdb-x", "exec", "-T", "db", "sh"]
        return 1, "pg_dump: error: connection refused"

    engine = DockerEngine(runner=lambda *a: None, pipe_runner=pipe)
    with pytest.raises(DockerEngineError) as exc:
        asyncio.run(engine.exec_to_gzip("tdb-x", "db", "pg_dump", "/tmp/never"))
    assert "connection refused" in exc.value.message and exc.value.code == 502


def test_logs_are_plain_unless_times_are_asked_for():
    calls: list[list[str]] = []

    async def runner(argv, stdin, env):
        calls.append(argv)
        return (0, "app-1  | hi\n", "")

    assert asyncio.run(_engine(runner).logs("blog", tail=40)) == "app-1  | hi\n"
    asyncio.run(_engine(runner).logs("blog", tail=9, since="15m", timestamps=True))
    plain = ["docker", "compose", "-p", "blog", "logs", "--no-color", "--tail"]
    assert calls == [[*plain, "40"], [*plain, "9", "--since", "15m", "--timestamps"]]


def test_keep_up_changes_only_running_services_without_a_rule():
    def container(cid, project, service, rule):
        return {
            "Id": cid, "Name": f"/{project}-{service}-1",
            "Config": {"Labels": {"com.docker.compose.project": project, "com.docker.compose.service": service}},
            "HostConfig": {"RestartPolicy": {"Name": rule}},
        }

    did = []

    async def runner(argv, stdin, env):
        did.append(argv[1:])
        if argv[1] == "ps":
            return (0, "a\nb\nc\nd\n", "")
        if argv[1] == "inspect":
            return (0, json.dumps([
                container("a", "blog", "web", "no"), container("b", "blog", "db", "always"),
                container("c", "blog", "setup", "no"), container("d", "elsewhere", "web", "no"),
            ]), "")
        return (0, "", "")

    assert asyncio.run(_engine(runner).keep_up({"blog": {"web", "db"}})) == ["blog-web-1"]
    assert did[-1] == ["update", "--restart", "unless-stopped", "a"]


# ── The router on the network of each app ─────────────────────────────────


@pytest.fixture
def edge(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "edge_network", "tetra-edge")
    monkeypatch.setattr(get_settings(), "apps_base_domain", "apps.example")
    monkeypatch.setattr(get_settings(), "edge_container", "router")


def _recorder(answers=None):
    """What was asked of Docker, without the options of Compose."""
    did: list[str] = []

    async def runner(argv, stdin, env):
        words = [w for w in argv[1:] if w in ("network", "connect", "disconnect", "up", "down", "router")
                 or w.endswith("_default")]
        did.append(" ".join(words))
        for part, answer in (answers or {}).items():
            if part in did[-1]:
                return answer(did) if callable(answer) else answer
        return (0, "", "")

    return runner, did


def test_the_router_joins_the_network_of_an_app(edge):
    runner, did = _recorder()
    asyncio.run(_engine(runner).deploy_public_stack("blog", "services: {}", {}))
    # Before, so a new version of an app that runs has no moment without it, and after, because
    # the first start makes the network.
    assert did == ["network connect blog_default router", "up", "network connect blog_default router"]


def test_an_app_runs_even_when_the_router_cannot_join(edge):
    runner, did = _recorder({"connect": (1, "", "Error response from daemon: No such container: router")})
    assert asyncio.run(_engine(runner).deploy_public_stack("blog", "services: {}", {}))["ok"]


def test_the_router_leaves_before_the_app_is_removed(edge):
    # Docker doesn't remove a network that somebody is still on.
    runner, did = _recorder({"disconnect": (1, "", "router is not connected to the network")})
    asyncio.run(_engine(runner).remove_stack("blog"))
    assert did == ["network disconnect blog_default router", "down"]


def test_the_router_comes_back_when_the_app_cannot_be_removed(edge):
    runner, did = _recorder({"down": (1, "", "no")})
    with pytest.raises(DockerEngineError):
        asyncio.run(_engine(runner).remove_stack("blog"))
    assert did[-1] == "network connect blog_default router"


def test_without_a_router_networks_are_left_alone():
    runner, did = _recorder()
    engine = _engine(runner)
    asyncio.run(engine.deploy_public_stack("blog", "services: {}", {}))
    asyncio.run(engine.remove_stack("blog"))
    assert did == ["up", "down"]


def test_a_new_router_joins_every_app(edge, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    did: list[str] = []

    async def runner(argv, stdin, env):
        if argv[1] == "ps":
            return (0, "\n".join(json.dumps({"name": s, "stack": s}) for s in ("wiki", "blog", "blog_domains", "")), "")
        did.append(argv[-2])
        return (0, "", "")

    asyncio.run(_engine(runner).let_router_in_everywhere())
    assert did == ["blog_default", "wiki_default"]


def _with_volumes(there: dict[str, str], stuck: set[str] = frozenset(), mounts: list[str] = ()):
    calls: list[list[str]] = []

    async def runner(argv, stdin, env):
        calls.append(argv[1:])
        if argv[1:3] == ["volume", "ls"]:
            return 0, "".join(f"{name}\t{stack}\n" for name, stack in there.items()), ""
        if argv[1:3] == ["volume", "rm"]:
            if argv[3] in stuck:
                return 1, "", "volume is in use"
            there.pop(argv[3], None)
            return 0, "", ""
        if "ps" in argv:
            return 0, json.dumps([{"ID": "c1"}]) if mounts else "", ""
        return 0, json.dumps([{"Mounts": [{"Type": "volume", "Name": m} for m in mounts]}]), ""

    return _engine(runner), calls


def test_volumes_of_a_stack_are_those_it_made_and_those_it_uses():
    there = {"blog_db": "blog", "blog_files": "", "shop_db": "shop", "blog_x_db": ""}
    engine, _ = _with_volumes(there, mounts=["blog_db", "blog_files", "shop_db"])
    assert asyncio.run(engine.stack_volumes("blog")) == ["blog_db", "blog_files"]


def test_leftover_volumes_are_those_a_new_stack_would_get():
    """Compose joins the name and the key with "_", so "blog" with "x_db" meets "blog_x" with "db"."""
    there = {"blog_db": "blog", "blog_files": "", "blog_x_db": "blog_x", "blog_y": "", "shop_db": "shop"}
    compose = "services: {}\nvolumes: {files: {}, x_db: }\n"
    engine, _ = _with_volumes(there)
    assert asyncio.run(engine.leftover_volumes("blog", compose)) == ["blog_db", "blog_files", "blog_x_db"]
    assert asyncio.run(engine.leftover_volumes("news", "services: {}")) == []


def test_removing_volumes_says_which_are_still_there():
    there = {"blog_db": "blog", "blog_files": "blog"}
    engine, calls = _with_volumes(there, stuck={"blog_db"})
    assert asyncio.run(engine.remove_volumes(["blog_db", "blog_files", "gone"])) == ["blog_db"]
    assert asyncio.run(engine.remove_volumes([])) == []
    assert [c[2] for c in calls if c[1] == "rm"] == ["blog_db", "blog_files", "gone"]


# ── What backups of mail need ────────────────────────────────────────────────


def _answers(calls, code=0, out="", err=""):
    async def runner(argv, stdin, env):
        calls.append(argv)
        return code, out, err

    return _engine(runner)


def test_a_subfolder_of_a_volume_is_mounted_alone():
    assert Mount("mail", "/target", folder="_restored/x").as_option() == (
        "type=volume,source=mail,target=/target,volume-subpath=_restored/x"
    )


@pytest.mark.parametrize("folder", ["../x", "/x", "a/../../x", "a,b", "a/./b", "a//b", ".", "a\n", " a", 'a"b'])
def test_a_subfolder_never_leads_out(folder):
    with pytest.raises(ValueError):
        Mount("mail", "/target", folder=folder).as_option()


@pytest.mark.parametrize(
    ("said", "fine"), [("1.45", True), ("1.100", True), ("2.0", True), ("1.44", False), ("", False)]
)
def test_an_old_docker_never_gets_a_subfolder(said, fine):
    """It would show the whole volume instead, without a word."""
    calls = []

    async def runner(argv, stdin, env):
        calls.append(argv)
        return (0, f"{said}\n" if argv[1] == "version" else "", "")

    def once(folder):
        return asyncio.run(_engine(runner).run_once(
            "x", [], name="n", mounts=[Mount("mail", "/target", folder=folder)], env={}, network=False,
        ))

    if fine:
        assert once("x")[0] == 0
    else:
        with pytest.raises(DockerEngineError, match="Docker 26"):
            once("x")
        assert not any(argv[1] == "run" for argv in calls)
    calls.clear()
    once("")
    assert [argv[1] for argv in calls] == ["run"]


def test_only_a_volume_has_subfolders():
    with pytest.raises(ValueError):
        Mount("/srv/mail", "/target", folder="x").as_option()


def test_the_stacks_that_have_a_service_and_where_they_were_started():
    calls = []
    out = (
        '{"stack":"post","folder":"/opt/post"}\n{"stack":"post","folder":"/opt/post"}\n'
        '{"stack":"other","folder":""}\n{"stack":"","folder":""}\n'
    )
    engine = _answers(calls, out=out)
    assert asyncio.run(engine.stacks_with("dovecot-mailcow")) == {"post": "/opt/post", "other": ""}
    assert "label=com.docker.compose.service=dovecot-mailcow" in calls[0]
    assert "--all" in calls[0], "a mail server that is stopped is still one"


def test_the_volumes_of_a_stack_by_the_names_compose_gives_them():
    calls = []
    out = '{"volume":"vmail-vol-1","name":"post_vmail-vol-1"}\n{"volume":"","name":"loose"}\n'
    assert asyncio.run(_answers(calls, out=out).volumes_of("post")) == {"vmail-vol-1": "post_vmail-vol-1"}
    assert "label=com.docker.compose.project=post" in calls[0]


def test_what_a_script_in_a_service_says():
    calls = []
    assert asyncio.run(_answers(calls, out="hi\n").exec_output("post", "db", "echo hi")) == "hi\n"
    assert calls[0] == [
        "docker", "compose", "-p", "post", "exec", "-T", "db", "sh", "-c", "echo hi",
    ]


def test_a_script_that_fails_in_a_service_is_an_error():
    with pytest.raises(DockerEngineError) as failed:
        asyncio.run(_answers([], code=1, err="no such table").exec_output("post", "db", "ask"))
    assert "no such table" in failed.value.message


# ── Volumes that are filled before a version starts ──────────────────────


class Docker:
    """Answers by the start of the command, and writes down what was asked."""

    def __init__(self, **answers):
        self.answers = {key.replace("_", " "): value for key, value in answers.items()}
        self.asked: list[list[str]] = []
        self.joined: list[tuple[list[str], list[str]]] = []
        self.halves = (0, "", 0, "")

    async def run(self, argv, stdin, env):
        self.asked.append(argv[1:])
        line = " ".join(argv[1:])
        found = [key for key in self.answers if line.startswith(key)]
        answer = self.answers[max(found, key=len)] if found else ""
        if callable(answer):
            answer = answer(argv[1:])
        return answer if isinstance(answer, tuple) else (0, answer, "")

    async def join(self, source, target, enough_room):
        self.joined.append((source[1:], target[1:]))
        if isinstance(self.halves, BaseException):
            raise self.halves
        return self.halves

    def engine(self):
        return DockerEngine(runner=self.run, joined=self.join)

    def lines(self, start):
        return [line for argv in self.asked if (line := " ".join(argv)).startswith(start)]


def test_a_volume_is_made_as_compose_would_make_it():
    docker = Docker(volume_inspect="shop\n")
    assert asyncio.run(docker.engine().make_volume("shop", "uploads")) == "shop_uploads"
    assert docker.lines("volume create") == [
        "volume create --label com.docker.compose.project=shop --label com.docker.compose.volume=uploads shop_uploads"
    ]


@pytest.mark.parametrize("label", ["blog", ""])
def test_another_stacks_volume_of_that_name_is_refused(label):
    docker = Docker(volume_inspect=label + "\n")
    with pytest.raises(DockerEngineError) as problem:
        asyncio.run(docker.engine().make_volume("shop", "uploads"))
    assert problem.value.code == 409
    assert "blog" not in str(problem.value)


def test_whose_volumes_are():
    docker = Docker(volume_ls="shop_a\tshop\nblog_x_db\tblog\nloose\t\n")
    found = asyncio.run(docker.engine().owners_of(["shop_a", "blog_x_db", "loose", "gone"]))
    assert found == {"shop_a": "shop", "blog_x_db": "blog", "loose": ""}


@pytest.mark.parametrize("answer, empty", [("", True), (".git\n", False)])
def test_whether_a_volume_is_empty(answer, empty):
    docker = Docker(run=answer)
    assert asyncio.run(docker.engine().is_empty("shop_a")) is empty
    assert "source=shop_a,target=/v,readonly" in docker.lines("run")[0]


def test_a_helper_that_fails_is_an_error_and_not_an_empty_volume():
    docker = Docker(run=(125, "", "no such image"))
    for work in ("is_empty", "clear"):
        with pytest.raises(DockerEngineError):
            asyncio.run(getattr(docker.engine(), work)("shop_a"))


def _users(argv):
    """`docker cp CONTAINER:/etc/passwd -` gives a tar."""
    import io
    import tarfile

    name = argv[1].rpartition("/")[2]
    text = {
        "passwd": "root:x:0:0::/root:/bin/sh\nnode:x:1000:1000::/home/node:/bin/sh\nbad\n",
        "group": "root:x:0:\nwww:x:82:node\n",
    }[name].encode()
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        info = tarfile.TarInfo(name)
        info.size = len(text)
        tar.addfile(info, io.BytesIO(text))
    return 0, out.getvalue().decode(), ""


@pytest.mark.parametrize("user, owner", [
    ("", (0, 0)), ("root", (0, 0)), ("0", (0, 0)), ("1000", (1000, 1000)), ("4321", (4321, 0)),
    ("1000:1001", (1000, 1001)), ("node", (1000, 1000)), ("node:www", (1000, 82)), ("nobody-here", None),
    ("node:nogroup", None),
])
def test_who_the_image_runs_as(user, owner):
    docker = Docker(image_inspect=json.dumps({"User": user}), create="abc\n", cp=_users)
    assert asyncio.run(docker.engine().image_user("shop:1")) == owner
    assert not docker.lines("run") and not docker.lines("start")
    assert len(docker.lines("rm --force --volumes")) == len(docker.lines("create"))


def test_an_image_without_a_list_of_users():
    docker = Docker(
        image_inspect=json.dumps({"User": "node"}), create="abc\n", cp=(1, "", "Could not find the file")
    )
    assert asyncio.run(docker.engine().image_user("shop:1")) is None
    assert docker.lines("rm --force --volumes")


def test_the_folders_an_image_declares():
    docker = Docker(image_inspect=json.dumps({"Volumes": {"/data": {}, "/srv/": {}}}))
    assert asyncio.run(docker.engine().declared_folders("shop:1")) == {"/data", "/srv"}
    assert asyncio.run(Docker(image_inspect='{"Volumes":null}').engine().declared_folders("shop:1")) == set()


def _bring(docker, folder="/app/uploads"):
    return asyncio.run(docker.engine().bring_files("old", folder, "shop_uploads", enough_room=lambda: True))


def _packed(uid=0, gid=0, mode=0o755):
    """The start of what `docker cp CONTAINER:FOLDER/. -` gives: the folder itself, then its files."""
    import io
    import tarfile

    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name, kind in (("./", tarfile.DIRTYPE), ("./photo", tarfile.REGTYPE)):
            info = tarfile.TarInfo(name)
            info.type, info.uid, info.gid, info.mode, info.mtime = kind, uid, gid, mode, 1.5
            tar.addfile(info)
    return out.getvalue().decode()[:1536 + 200]  # cut off in the middle of what follows


def test_files_go_from_one_container_into_the_volume_of_another():
    docker = Docker(create="helper\n", **{"-c": _packed(1500, 1600, 0o2775)})
    assert _bring(docker) is True
    assert docker.joined == [(["cp", "old:/app/uploads/.", "-"], ["cp", "-", "helper:/v"])]
    assert "type=volume,source=shop_uploads,target=/v" in docker.lines("create")[0]
    assert "--name tetra-fill-shop_uploads" in docker.lines("create")[0]
    assert docker.lines("rm --force --volumes helper")
    assert not docker.lines("start")
    # Docker leaves out the folder itself when it unpacks into one that is there.
    (given,) = docker.lines("run")
    assert "source=shop_uploads,target=/v" in given and given.endswith("1500:1600 2775")


def test_a_top_folder_that_cant_be_read_fails_the_copy():
    """The app might not be able to write into it, and nobody would see why."""
    docker = Docker(create="helper\n", **{"-c": ""})
    with pytest.raises(DockerEngineError):
        _bring(docker)


def test_a_folder_that_isnt_there_brings_nothing():
    docker = Docker(create="helper\n")
    docker.halves = (1, "Error response from daemon: Could not find the file /app/uploads/. in container old", 0, "")
    assert _bring(docker) is False
    assert docker.lines("rm --force --volumes helper")


@pytest.mark.parametrize("halves, there", [
    ((0, "", 0, ""), True), ((1, "write /dev/stdout: broken pipe", 0, ""), True),
    ((1, "Error response from daemon: Could not find the file /x in container old", 0, ""), False),
])
def test_whether_a_folder_is_there(halves, there):
    docker = Docker()
    docker.halves = halves
    assert asyncio.run(docker.engine().has_folder("old", "/x")) is there
    docker.halves = (1, "not a directory", 0, "")
    with pytest.raises(DockerEngineError):
        asyncio.run(docker.engine().has_folder("old", "/x"))


@pytest.mark.parametrize("halves", [(1, "not a directory", 0, ""), (0, "", 1, "no space left"), (1, "x", 1, "y")])
def test_a_failed_half_fails_the_whole(halves):
    docker = Docker(create="helper\n")
    docker.halves = halves
    with pytest.raises(DockerEngineError):
        _bring(docker)
    assert docker.lines("rm --force --volumes helper")


def test_helpers_are_removed_also_after_a_cancel():
    docker = Docker(create="helper\n")
    docker.halves = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        _bring(docker)
    assert docker.lines("rm --force --volumes helper")


def test_the_images_own_files_come_from_a_container_that_never_runs():
    docker = Docker(
        create=lambda argv: "helper\n" if "tetra-fill-shop_uploads" in argv else "fresh\n", **{"-c": _packed()}
    )
    engine = docker.engine()
    assert asyncio.run(engine.bring_from_image("shop:1", "/app/uploads", "shop_uploads", enough_room=lambda: True))
    assert docker.joined[0][0] == ["cp", "fresh:/app/uploads/.", "-"]
    assert docker.lines("rm --force --volumes fresh") and not docker.lines("start")


def test_two_processes_joined_by_a_pipe(tmp_path):
    from app.services.docker_engine import NoRoom, _default_joined

    out = tmp_path / "out"
    many = "import sys; sys.stdout.write('x' * 3000000)"
    taking = f"import sys; open({str(out)!r}, 'w').write(str(len(sys.stdin.read()))); sys.exit(3)"
    import sys

    async def run(source, target, room=lambda: True):
        return await asyncio.wait_for(
            _default_joined([sys.executable, "-c", source], [sys.executable, "-c", target], room), 60
        )

    assert asyncio.run(run(many, taking))[::2] == (0, 3)
    assert out.read_text() == "3000000"
    # Neither half is waited for in vain when the other one ends.
    assert asyncio.run(run(many, "import sys; sys.exit(4)"))[2] == 4
    with pytest.raises(NoRoom):
        asyncio.run(run("import time; time.sleep(600)", "import sys; sys.stdin.read()", lambda: False))


def test_a_folder_in_a_volume_counts_with_the_volumes_size():
    seen = [{"Id": "old", "SizeRw": 5000, "Mounts": [
        {"Type": "volume", "Name": "anon", "Destination": "/data"},
        {"Type": "volume", "Name": "other", "Destination": "/other"},
    ]}]
    docker = Docker(inspect=json.dumps(seen), run="7\t/v/0\n")
    engine = docker.engine()
    assert asyncio.run(engine.size_to_bring("old", "/data/uploads")) == 5000 + 7 * 1024
    assert "source=anon" in docker.lines("run")[0] and "other" not in docker.lines("run")[0]
    assert asyncio.run(engine.size_to_bring("old", "/app")) == 5000


def _container(id, status, started, mounts=()):
    return {
        "Id": id, "State": {"Status": status, "StartedAt": started},
        "Mounts": [{"Type": "volume", "Name": n, "Destination": d} for d, n in mounts],
    }


def test_of_two_containers_the_one_started_last_counts():
    docker = Docker(
        compose=json.dumps([{"ID": "a"}, {"ID": "b"}, {"ID": "c"}]),
        inspect=json.dumps([
            _container("a", "exited", "2026-12-27T10:00:00.5Z"),
            _container("b", "running", "2026-12-27T11:00:00Z", [("/data", "shop_data")]),
            _container("c", "created", "0001-01-01T00:00:00Z"),
        ]),
    )
    found = asyncio.run(docker.engine().newest_container("shop"))
    assert (found.id, found.state, found.mounts) == ("b", "running", {"/data": "shop_data"})


def test_one_that_never_started_is_none():
    docker = Docker(
        compose=json.dumps([{"ID": "c"}]), inspect=json.dumps([_container("c", "created", "0001-01-01T00:00:00Z")])
    )
    assert asyncio.run(docker.engine().newest_container("shop")) is None


def test_what_an_app_was_started_with_leaves_out_what_its_image_has():
    old, new = _container("a", "exited", "2026-12-27T10:00:00Z"), _container("b", "running", "2026-12-27T11:00:00Z")
    old |= {"Config": {"Image": "shop:1", "Env": ["MODE=old"]}, "Image": "sha256:1"}
    new |= {
        "Config": {"Image": "shop:2", "Env": ["PATH=/bin", "NODE_ENV=test", "MODE=a=b", "EMPTY=", "ODD"]},
        "Image": "sha256:2",
    }
    docker = Docker(
        compose=json.dumps([{"ID": "a"}, {"ID": "b"}]), inspect=json.dumps([old, new]),
        image_inspect=json.dumps({"Env": ["PATH=/bin", "NODE_ENV=production"]}),
    )
    found = asyncio.run(docker.engine().started_with("shop"))
    assert found == ("shop:2", {"NODE_ENV": "test", "MODE": "a=b", "EMPTY": ""})
    assert docker.lines("image inspect")[0].endswith("sha256:2"), "the name may mean another image by now"
    assert asyncio.run(Docker(compose="[]").engine().started_with("shop")) is None


def test_removing_a_stack_with_its_volumes_ends_a_copy_into_them():
    docker = Docker(
        ps="tetra-fill-shop_uploads\ntetra-fill-shop_uploads-size\ntetra-fill-shop_x_data\n",
        volume_ls="shop_uploads\tshop\nshop_x_data\tshop_x\n",
    )
    asyncio.run(docker.engine().remove_stack("shop", volumes=True))
    # Not the one of another app, whose name begins the same.
    (removed,) = docker.lines("rm --force tetra-fill-")
    assert removed == "rm --force tetra-fill-shop_uploads tetra-fill-shop_uploads-size"
    down = next(i for i, argv in enumerate(docker.asked) if "down" in argv)
    assert docker.asked.index(removed.split()) < down


def test_parts_of_every_stack_with_one_question():
    asked: list[list[str]] = []

    async def runner(argv, stdin, env):
        asked.append(argv)
        lines = [
            {"stack": "shop", "name": "app", "state": "running", "said": "Up 3 days", "once": "False"},
            {"stack": "shop", "name": "migrate", "state": "exited", "said": "Exited (0) 3 days ago", "once": "False"},
            {"stack": "shop", "name": "mailer", "state": "exited", "said": "Exited (137) 2 hours ago", "once": "False"},
            {"stack": "shop", "name": "app", "state": "exited", "said": "Exited (1) 1 hour ago", "once": "True"},
            {"stack": "blog", "name": "app", "state": "restarting", "said": "Restarting (1) 4 seconds ago", "once": ""},
        ]
        return 0, "\n".join(json.dumps(line) for line in lines), ""

    found = asyncio.run(_engine(runner).parts_of_stacks())
    assert len(asked) == 1 and "--all" in asked[0]
    assert [(p.name, p.state, p.exit_code) for p in found["shop"]] == [
        ("app", "running", None), ("migrate", "exited", 0), ("mailer", "exited", 137),
    ]
    assert [(p.name, p.state, p.exit_code) for p in found["blog"]] == [("app", "restarting", 1)]


def _server(containers: str, volumes: str, answers: dict[str, str] | None = None):
    """What `docker ps` and `docker volume ls` say, and what other commands do by their first word."""
    async def runner(argv, stdin, env):
        if argv[1] == "ps":
            return (0, containers, "")
        if argv[1:3] == ["volume", "ls"]:
            return (0, volumes, "")
        return (0, (answers or {}).get(argv[1], ""), "")

    return _engine(runner)


def test_names_in_use_are_those_of_containers_and_of_volumes():
    """A stack that was stopped or taken down by hand is still somebody's."""
    engine = _server("mailserver\nmailserver\n\nblog_next-12345678\n", "data\t\nwiki_db\twiki\n")
    assert asyncio.run(NAMES_IN_USE(engine)) == {"mailserver", "blog_next-12345678", "wiki"}


@pytest.mark.parametrize("silent", ["ps", "volume"])
def test_a_docker_that_says_nothing_never_means_that_a_name_is_free(silent, monkeypatch):
    monkeypatch.setattr("app.services.docker_engine.LIST_STACKS_SECONDS", 0.05)

    async def runner(argv, stdin, env):
        if argv[1] == silent:
            await asyncio.sleep(5)
        return (0, "", "")

    with pytest.raises(DockerEngineError) as exc:
        asyncio.run(NAMES_IN_USE(_engine(runner)))
    assert exc.value.code == 504

    async def broken(argv, stdin, env):
        return (1, "", "no") if argv[1] == silent else (0, "", "")

    with pytest.raises(DockerEngineError):
        asyncio.run(NAMES_IN_USE(_engine(broken)))


def test_what_is_left_under_a_name_is_told_by_its_images_and_volumes():
    engine = _server(
        "aaa\nbbb\n", "blog_uploads\tblog\nwiki_db\twiki\n", {"inspect": "tetra-blog:1\ntetra-blog:2\n"}
    )
    assert asyncio.run(engine.left_under("blog")) == ({"tetra-blog:1", "tetra-blog:2"}, {"blog_uploads"})
    # No containers: nothing is inspected, which Docker would call an error.
    assert asyncio.run(_server("", "", {"inspect": "x"}).left_under("blog")) == (set(), set())


def test_the_labels_of_an_image_are_read_from_its_configuration():
    said = _server("", "", {"image": '{"Labels":{"tetra_1":"http://other.example"}}\n'})
    assert asyncio.run(LABELS_OF(said, "blog:1")) == {"tetra_1": "http://other.example"}
    assert asyncio.run(LABELS_OF(_server("", "", {"image": '{"Labels":null}'}), "blog:1")) == {}


def test_images_are_pulled_and_a_stack_is_started_line_by_line():
    asked, heard = [], []

    async def by_line(argv, stdin, env, on_line):
        asked.append((argv[4:], stdin, env))
        await on_line(f"line {len(asked)}")
        return 0, ""

    async def on_line(line):
        heard.append(line)

    engine = DockerEngine(runner=_engine(None)._run, line_runner=by_line)
    asyncio.run(engine.pull_images("blog", "services: {}", {"A": "1"}, on_line))
    asyncio.run(engine.deploy_stack("blog", "services: {}", {"A": "1"}, on_line=on_line))
    file = ["-f", "-", "--env-file", "/dev/null"]
    assert asked == [
        ([*file, "pull", "--policy", "missing"], "services: {}", {"A": "1"}),
        ([*file, "up", "-d", "--remove-orphans"], "services: {}", {"A": "1"}),
    ]
    assert heard == ["line 1", "line 2"]


def test_a_command_that_fails_is_named_by_its_last_line():
    async def by_line(argv, stdin, env, on_line):
        return 1, " web Pulling \nError response from daemon: no such image\n\n"

    async def nothing(line): ...

    with pytest.raises(DockerEngineError) as error:
        asyncio.run(DockerEngine(line_runner=by_line).pull_images("blog", "{}", {}, nothing))
    assert (error.value.code, error.value.message) == (
        502, "Error response from daemon: no such image (docker exit 1)",
    )


def test_how_a_stack_stands():
    def one(name, once="False", **state):
        return {
            "Id": f"id-{name}", "RestartCount": 2, "State": {"Status": "running", "ExitCode": 0} | state,
            "Config": {"Labels": {"com.docker.compose.service": name, "com.docker.compose.oneoff": once}},
        }

    async def runner(argv, stdin, env):
        if "ps" in argv:
            return 0, '[{"ID": "a"}, {"ID": "b"}, {"ID": "c"}]', ""
        assert argv[1:] == ["inspect", "a", "b", "c"]
        return 0, json.dumps([
            one("web", Health={"Status": "starting"}), one("db", Status="restarting", ExitCode=1), one("web", once="True"),
        ]), ""

    assert asyncio.run(_engine(runner).how_it_stands("blog")) == [
        Standing("id-db", "db", "restarting", 1, 2), Standing("id-web", "web", "running", 0, 2, "starting"),
    ]


def test_the_last_lines_of_a_container_with_its_errors():
    async def runner(argv, stdin, env):
        assert argv[1:] == ["logs", "--tail", "2", "c1"]
        return 0, "a\nb\n", "c\n"

    assert asyncio.run(_engine(runner).last_lines("c1", 2)) == ["b", "c"]
