"""Volumes of an app from Git with a real Docker: GitHub's machines run this (`real-docker` in
ci.yml). What only Docker can prove is here: whose the files are that come along, that the folder
stays writable for the app, and that Compose takes a volume that the panel made for its own."""

import json
import os
import subprocess

import pytest

from tests.test_real_docker import APP, containers, docker, panel, visitors_see, volumes  # noqa: F401

pytestmark = pytest.mark.skipif(
    os.environ.get("TETRA_REAL_DOCKER") != "1", reason="needs a Docker that it may fill with tests"
)

SERVE = "exec httpd -f -p 8000 -h /www"
VOLUMES = f"/apps/{APP}/volumes"


@pytest.fixture(autouse=True)
def none_left():
    """Compose leaves a volume that only the panel knows, and it would be in the next test's way."""
    before = volumes()
    yield
    for name in volumes() - before:
        subprocess.run(["docker", "volume", "rm", "--force", name], check=False)


def commit(folder, says: str, *lines: str, run: str = SERVE) -> None:
    code = folder / "acme" / "shop"
    code.mkdir(parents=True, exist_ok=True)
    git = ["git", "-C", str(code), "-c", "user.name=Ada Lind", "-c", "user.email=ada@git.example"]
    if not (code / ".git").exists():
        subprocess.run([*git, "init", "--quiet", "--initial-branch=main"], check=True)
    (code / "index.html").write_text(says + "\n")
    (code / "Dockerfile").write_text("\n".join([
        "FROM busybox:1.36", "COPY index.html /www/index.html", *lines, "EXPOSE 8000",
        f"CMD {json.dumps(['sh', '-c', run])}", "",
    ]))
    subprocess.run([*git, "add", "--all"], check=True)
    subprocess.run([*git, "commit", "--quiet", "--message", says], check=True)


def first(panel) -> str:  # noqa: F811
    return done(panel, panel.send("POST", "/deploys/git", json={
        "git_url": "https://github.com/acme/shop", "ref": "main", "name": APP, "port": 8000,
    }))["id"]


def done(panel, started: dict, status: str = "ready", seconds: float = 240) -> dict:  # noqa: F811
    row = panel.wait(started["deployment_id"], seconds)
    assert row["status"] == status, row
    return {**row, "id": started["deployment_id"]}


def deploy(panel, **more) -> dict:  # noqa: F811
    return done(panel, panel.send("POST", f"/deploys/{APP}/redeploy", json={}), **more)


def keep(panel, name: str, path: str) -> None:  # noqa: F811
    panel.send("POST", VOLUMES, json={"name": name, "path": path})


def inside(script: str, user: str = "") -> str:
    (app,) = [c for c in containers(APP) if c["State"]["Running"]]
    return docker("exec", *(["--user", user] if user else []), app["Id"], "sh", "-c", script)


def test_files_come_along_and_outlive_a_deploy_a_rollback_and_a_restart(panel, tmp_path):  # noqa: F811
    before = volumes()
    seed = "RUN mkdir -p /app/uploads/deep && echo seed > /app/uploads/seed.txt"
    commit(tmp_path, "one", seed)
    one = first(panel)
    inside("cd /app/uploads && printf mine > 'deep/my file' && chown 1234:2345 'deep/my file' && chmod 640 'deep/my file' "
           "&& chown 1500:1500 . && chmod 2775 . && ln -s seed.txt link")
    look = "cd /app/uploads && stat -c '%n %u %g %a' . seed.txt 'deep/my file' && readlink link && cat 'deep/my file'"
    written = inside(look, "0")

    keep(panel, "uploads", "/app/uploads")
    log = deploy(panel)["log"]
    assert "copying the files of /app/uploads" in log
    assert inside(look, "0") == written, "the files are as they were, with their owners"
    assert volumes() - before == {f"{APP}_uploads"}
    (kept,) = panel.send("GET", VOLUMES)["volumes"]
    assert (kept["in_use"], kept["holds_files"]) == (True, True)

    # Compose takes it for its own.
    label = docker("volume", "inspect", "--format", '{{index .Labels "com.docker.compose.project"}}', f"{APP}_uploads")
    assert label == APP and "not created by Docker Compose" not in log

    inside("echo later > /app/uploads/later.txt")
    commit(tmp_path, "two", seed)
    assert "copying the files" not in deploy(panel)["log"]
    assert visitors_see() == "two" and inside("cat /app/uploads/later.txt") == "later"
    done(panel, panel.send("POST", f"/deploys/{one}/rollback"))
    assert visitors_see() == "one" and inside("cat /app/uploads/later.txt") == "later"
    docker("restart", containers(APP)[0]["Id"])
    assert inside("cat /app/uploads/later.txt") == "later" and inside(look, "0") == written

    # A version that runs beside it, sees an empty volume and answers, but dies on the real files.
    commit(tmp_path, "three", seed, run=f"[ -f /app/uploads/later.txt ] && exit 1; {SERVE}")
    row = deploy(panel, status="error")
    assert visitors_see() == "one", row
    assert inside("cat /app/uploads/later.txt") == "later"

    # Removed without its data the volume stays, and its name is taken. With its data it goes.
    panel.send("DELETE", f"/apps/{APP}")
    assert containers(APP) == [] and volumes() - before == {f"{APP}_uploads"}
    refused = panel.http.post("/deploys/git", json={
        "git_url": "https://github.com/acme/shop", "ref": "main", "name": APP, "port": 8000,
    })
    assert refused.status_code == 409, refused.text


def test_removing_an_app_with_its_data_leaves_nothing(panel, tmp_path):  # noqa: F811
    before = volumes()
    commit(tmp_path, "one", "VOLUME /cache")
    first(panel)
    keep(panel, "data", "/data")
    keep(panel, "old", "/old")
    deploy(panel)
    panel.send("PATCH", f"{VOLUMES}/old", json={"attached": False})
    deploy(panel)
    assert {f"{APP}_data", f"{APP}_old"} <= volumes()
    panel.send("DELETE", f"/apps/{APP}", params={"volumes": True})
    assert volumes() <= before


@pytest.mark.parametrize("label", ["tetra_1=http://shop.example", "com.docker.compose.project=other"])
def test_an_image_cant_say_whose_its_container_is(panel, tmp_path, label):  # noqa: F811
    """A container gets the labels of its image, and by these the router and the panel know it."""
    commit(tmp_path, "one", f"LABEL {label}")
    row = panel.send("POST", "/deploys/git", json={
        "git_url": "https://github.com/acme/shop", "ref": "main", "name": APP, "port": 8000,
    })
    row = done(panel, row, status="error")
    name, _, value = label.partition("=")
    assert name in row["log"] and containers(APP) == []
    subprocess.run(
        ["docker", "build", "--quiet", "--tag", "labelled", str(tmp_path / "acme" / "shop")], check=True
    )
    made = docker("create", "labelled")
    try:
        assert docker("inspect", "--format", f'{{{{index .Config.Labels "{name}"}}}}', made) == value
    finally:
        subprocess.run(["docker", "rm", "--force", made], check=False)
        subprocess.run(["docker", "image", "rm", "--force", "labelled"], check=False)


@pytest.mark.parametrize("lines", [
    ["USER 1000"], ["USER 1000:2000"],
    ["RUN adduser -D -u 1500 shop", "USER shop"],
    ["RUN adduser -D -u 1500 shop && mkdir /data && echo seed > /data/seed && chown -R shop /data", "USER shop"],
])
def test_an_app_that_isnt_root_can_write_to_its_new_volume(panel, tmp_path, lines):  # noqa: F811
    commit(tmp_path, "one", *lines)
    first(panel)
    keep(panel, "data", "/data")
    log = deploy(panel)["log"]
    assert "can't tell which user" not in log
    assert inside("echo mine > /data/mine && mkdir /data/more && cat /data/mine") == "mine"
    if "seed" in "".join(lines):
        assert inside("cat /data/seed") == "seed"


def test_what_an_app_writes_until_its_end_is_in_the_volume(panel, tmp_path):  # noqa: F811
    writes = (
        "mkdir -p /log; trap 'echo end >> /log/all; exit 0' TERM; httpd -p 8000 -h /www; "
        "n=0; while :; do n=$((n + 1)); echo $n >> /log/all; sleep 0.05; done"
    )
    commit(tmp_path, "one", run=writes)
    first(panel)
    keep(panel, "log", "/log")
    deploy(panel)
    lines = inside("cat /log/all").splitlines()
    old = lines[:lines.index("end")]
    assert old == [str(n) for n in range(1, len(old) + 1)] and len(old) > 20
    assert lines[len(old) + 1] == "1", "the new version goes on in the same file"


def test_a_declared_folder_lets_go_of_a_detached_or_moved_volume(panel, tmp_path):  # noqa: F811
    before = volumes()
    commit(tmp_path, "one", "VOLUME /data /other")
    first(panel)
    inside("echo a > /data/a; echo b > /other/b")
    keep(panel, "data", "/data")
    deploy(panel)
    assert inside("cat /data/a /other/b").split() == ["a", "b"]
    assert len(volumes() - before) == 2, "the one without a name that it replaced is gone"

    panel.send("PATCH", f"{VOLUMES}/data", json={"attached": False})
    deploy(panel)
    assert inside("ls /data; cat /other/b") == "b"
    panel.send("PATCH", f"{VOLUMES}/data", json={"path": "/moved", "attached": True})
    deploy(panel)
    assert inside("ls /data; cat /moved/a /other/b").split() == ["a", "b"]

    panel.send("PATCH", f"{VOLUMES}/data", json={"attached": False})
    busy = panel.http.delete(f"{VOLUMES}/data", params={"confirm": "data"})
    assert (busy.status_code, busy.json()["detail"]) == (409, "The running version still uses it. Deploy first.")
    deploy(panel)
    assert panel.http.delete(f"{VOLUMES}/data", params={"confirm": "data"}).status_code == 204
    assert f"{APP}_data" not in volumes() and inside("cat /other/b") == "b"


def test_a_file_of_more_than_8_gb_comes_along(panel, tmp_path):  # noqa: F811
    commit(tmp_path, "one", "RUN mkdir /data")
    first(panel)
    inside("truncate -s 8200M /data/big && echo end >> /data/big")
    size = inside("stat -c %s /data/big")
    keep(panel, "data", "/data")
    deploy(panel, seconds=900)
    assert inside("stat -c %s /data/big; tail -c 4 /data/big").split() == [size, "end"]
