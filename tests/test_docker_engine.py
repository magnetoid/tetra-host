import asyncio
import json

import pytest

from app.services.docker_engine import (
    DockerEngine,
    DockerEngineError,
    Mount,
    _parse_json_objects,
    sanitize_project_name,
)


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
        if in_use and argv[1] == "volume":
            return 1, "", "volume is in use"
        return 0, "", ""

    assert asyncio.run(_engine(runner).remove_stack("blog", volumes=volumes))["ok"]
    asked = [c for c in calls if c[1] == "volume"]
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
