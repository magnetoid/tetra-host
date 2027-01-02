"""How an app is and what its buttons do, with a real Docker: GitHub's machines run this
(`real-docker` in ci.yml). Only Docker can tell how it calls a helper that has ended, what a restart
does to one, and which variables a container still has after it."""

import base64
import json
import os
import subprocess
import time

import pytest

from app.config import get_settings
from app.services.app_catalog import AppTemplate
from tests.plugin_people import seed_people
from tests.test_real_docker import APP, docker, panel, visitors_see  # noqa: F401
from tests.test_real_volumes import commit, deploy, done, first, inside, keep, none_left  # noqa: F401

pytestmark = pytest.mark.skipif(
    os.environ.get("TETRA_REAL_DOCKER") != "1", reason="needs a Docker that it may fill with tests"
)

# ── An app of several parts ───────────────────────────────────────────────

WIKI = "wiki-real-state"
# "web" dies while the file "mood" says bad, and "setup" ends with the number in the file "code".
COMPOSE = """
services:
  web:
    image: busybox:1.36
    command:
      - sh
      - -c
      - |
        grep -qs bad /data/mood && exit 1
        trap 'exit 0' TERM
        while :; do sleep 0.2; done
    restart: unless-stopped
    volumes: ["data:/data"]
  setup:
    image: busybox:1.36
    command: ["sh", "-c", "exit $$(cat /data/code 2>/dev/null || echo 0)"]
    restart: "no"
    volumes: ["data:/data"]
volumes: {data: {}}
"""


def write(name: str, says: str) -> None:
    docker("run", "--rm", "--volume", f"{WIKI}_data:/data", "busybox:1.36", "sh", "-c", f"echo {says} > /data/{name}")


@pytest.fixture
def owner(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)

    async def get_template(self, slug):
        return AppTemplate(slug=slug, name="Wiki", compose_b64=base64.b64encode(COMPOSE.encode()).decode())

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.get_template", get_template)
    yield seed_people(client).owner
    subprocess.run(["docker", "compose", "-p", WIKI, "down", "--volumes"], check=False)


def test_a_helper_that_ended_counts_only_when_it_failed(client, owner):
    def press(button: str) -> None:
        answer = client.post(f"/api/v1/apps/{WIKI}/{button}", headers=owner)
        assert answer.status_code == 200, answer.text

    def becomes(state: str, *problems: str, seconds: float = 60) -> None:
        until = time.monotonic() + seconds
        while True:
            [app] = client.get(f"/api/v1/console/projects/{WIKI}", headers=owner).json()["services"]
            is_now = (app["state"], [p["what"] for p in app["problems"]])
            if is_now == (state, list(problems)):
                return
            assert time.monotonic() < until, f"{is_now}, and Docker says {docker('compose', 'ls', '--all')}"
            time.sleep(0.5)

    installed = client.post("/api/v1/apps/install", headers=owner, json={"slug": "wiki", "name": WIKI})
    assert installed.status_code == 200, installed.text
    becomes("running")

    write("code", "3")
    press("restart")
    becomes("running", "setup stopped with an error")
    write("code", "0")
    press("restart")
    becomes("running")

    press("stop")
    becomes("stopped")
    press("start")
    becomes("running")

    write("mood", "bad")
    press("restart")
    becomes("stopped", "Keeps crashing")
    write("mood", "good")
    press("restart")
    becomes("running")

    # As a backup leaves it that was cut off.
    [web] = docker("ps", "--quiet", "--filter", f"label=com.docker.compose.project={WIKI}").split()
    docker("pause", web)
    becomes("stopped", "Stands still since its backup")
    press("restart")
    becomes("running")


def test_an_app_that_keeps_stopping_is_taken_back_with_its_last_words(client, owner, monkeypatch):
    monkeypatch.setattr("app.modules.apps.installing.CHECK_SECONDS", 25)
    stops = """
services:
  web:
    image: busybox:1.36
    command: ["sh", "-c", "echo the license key is missing; echo $$KEY; exit 1"]
    environment: ["KEY=${SERVICE_PASSWORD_WEB}"]
    restart: unless-stopped
"""

    async def get_template(self, slug):
        return AppTemplate(slug=slug, name="Wiki", compose_b64=base64.b64encode(stops.encode()).decode())

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.get_template", get_template)
    answer = client.post("/api/v1/apps/install", headers=owner, json={"slug": "wiki", "name": WIKI})
    assert (answer.status_code, answer.json()["detail"]) == (502, "web keeps stopping.")
    [installation] = client.get("/api/v1/deploys", headers=owner).json()
    log = client.get(f"/api/v1/deploys/{installation['id']}", headers=owner).json()["log"].splitlines()
    assert "  web | the license key is missing" in log and "  web | ••••••" in log
    assert any("Container" in line and "Started" in line for line in log), log
    assert docker("ps", "--all", "--quiet", "--filter", f"label=com.docker.compose.project={WIKI}") == ""


# ── Variables that wait ───────────────────────────────────────────────────

SAYS = 'echo "$(cat /code) $COLOR" > /www/index.html; exec httpd -f -p 8000 -h /www'


def code(says: str) -> str:
    return f"RUN echo {says} > /code"


def paint(panel, color: str) -> None:  # noqa: F811
    panel.send("POST", f"/deploys/{APP}/env", json={"key": "COLOR", "value": color})


def waits(panel) -> dict:  # noqa: F811
    return panel.send("GET", f"/deploys/{APP}/env/waiting")


def given() -> str:
    return inside('echo "$COLOR"')


def test_a_restart_keeps_the_old_variable_and_applying_brings_the_new_one(panel, tmp_path):  # noqa: F811
    commit(tmp_path, "one", code("one"), run=SAYS)
    first(panel)
    paint(panel, "red")
    live = deploy(panel)
    assert visitors_see() == "one red"
    assert waits(panel) == {"waiting": False, "applies": "", "unreadable": []}

    paint(panel, "blue")
    commit(tmp_path, "two", code("two"), run=SAYS)
    wait = {"waiting": True, "applies": live["commit"], "unreadable": []}
    assert waits(panel) == wait
    panel.send("POST", f"/apps/{APP}/restart")
    assert given() == "red", "a restart starts the container that is there"
    assert waits(panel) == wait

    done(panel, panel.send("POST", f"/deploys/{APP}/redeploy", json={"commit": wait["applies"]}))
    assert visitors_see() == "one blue", "the variable is new and the code isn't"
    assert waits(panel)["waiting"] is False


def test_the_old_version_comes_back_with_the_variables_it_had(panel, tmp_path):  # noqa: F811
    # It starts beside the old one, where its folder is empty, and dies on the real files.
    run = f'[ "$COLOR" = bad ] && [ -f /data/mine ] && exit 1; {SAYS}'
    commit(tmp_path, "one", code("one"), run=run)
    first(panel)
    keep(panel, "data", "/data")
    paint(panel, "red")
    deploy(panel)
    inside("echo mine > /data/mine")

    paint(panel, "bad")
    row = deploy(panel, status="error")
    assert visitors_see() == "one red", json.dumps(row)
    assert (given(), inside("cat /data/mine")) == ("red", "mine")
    assert waits(panel)["waiting"] is True
