"""An installation from the marketplace, seen while it goes on."""

import asyncio
import base64
from dataclasses import replace
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import Deployment, TenantResource, WorkspaceApp
from app.modules.apps import installing
from app.modules.apps.installing import HIDDEN, Installation
from app.modules.console.service import ConsoleService
from app.services.app_catalog import AppTemplate
from app.services.docker_engine import DockerEngine, DockerEngineError, Standing
from tests.plugin_people import seed_people

COMPOSE = "services:\n  db:\n    image: mysql:8\n  web:\n    image: ghost:5\n    environment: [SERVICE_FQDN_WEB]\n"
RUNS = Standing("c1", "web", "running", 0, 0)
DB = Standing("c2", "db", "running", 0, 0)


class Engine:
    """Docker, as far as an installation sees it. ``looks`` is how the stack stands at each look; the last one stays."""

    def __init__(self, *looks) -> None:
        self.looks, self.did, self.writes = list(looks or [[DB, RUNS]]), [], {}

    async def pull_images(self, project, compose, env, on_line):
        self.did.append("pull")
        for line in self.writes.get("pull", []):
            await on_line(line)

    async def deploy_public_stack(self, project, compose, env, *, on_line):
        self.did.append("up")
        for line in self.writes.get("up", []):
            if isinstance(line, Exception):
                raise line
            await on_line(line)

    async def how_it_stands(self, project):
        look = self.looks.pop(0) if len(self.looks) > 1 else self.looks[0]
        if isinstance(look, Exception):
            raise look
        return look

    async def last_lines(self, container, count):
        return [f"{container} says s3cret-password"]


@pytest.fixture
def times(monkeypatch):
    """A second of an installation takes none here."""
    clock = SimpleNamespace(now=0.0)
    real = asyncio.sleep

    async def sleep(seconds):
        clock.now += seconds
        await real(0)

    loop = SimpleNamespace(time=lambda: clock.now)
    monkeypatch.setattr(installing, "asyncio", SimpleNamespace(
        **{name: getattr(asyncio, name) for name in (
            "CancelledError", "Event", "create_task", "shield", "timeout", "wait",
        )},
        sleep=sleep, get_running_loop=lambda: loop,
    ))
    return clock


def _of(engine, env=None) -> Installation:
    async def take_back(): ...

    return Installation(
        engine, tenant_id="t", project="blog", template=AppTemplate(slug="ghost", name="Ghost"), compose=COMPOSE,
        env=env or {}, domain="blog.example.com", record_id="r", take_back=take_back,
    )


def test_it_says_what_it_does_without_passwords_or_progress_bars(times):
    engine = Engine()
    engine.writes = {
        "pull": [
            " web Pulling ", " a1b2c3 Pulling fs layer ", " a1b2c3 Downloading [>      ]  1MB/29MB",
            " a1b2c3 Downloading [==>    ]  3.1MB/29MB", " a1b2c3 Pull complete ", "",
        ],
        "up": [" Container blog-web-1  Started", "a warning with s3cret-password in it"],
    }
    work = _of(engine, {
        "SERVICE_PASSWORD_DB": "s3cret-password", "SERVICE_FQDN_WEB": "blog.example.com", "SERVICE_USER_DB": "ghostuser",
    })
    asyncio.run(work._install())
    assert work.log == [
        "→ installing Ghost as blog", "  db: mysql:8", "  web: ghost:5",
        "✓ made 1 password for it, hidden in this log", "→ its address will be blog.example.com",
        " web Pulling", "a1b2c3 Pulling fs layer", "a1b2c3 Downloading", " a1b2c3 Pull complete",
        " Container blog-web-1  Started", f"a warning with {HIDDEN} in it",
        "→ looking whether it keeps running", "  db runs, web runs", "✓ live at https://blog.example.com",
    ]
    assert [(s["name"], s["state"], s["line"]) for s in work.steps.view()] == [
        ("prepare", "done", 0), ("download", "done", 5), ("start", "done", 9), ("check", "done", 11),
    ]
    assert times.now >= installing.STEADY_SECONDS


def _stops(n: int) -> Standing:
    return replace(RUNS, state="restarting", exit_code=1, restarts=n)


def test_an_app_that_keeps_stopping_fails(times):
    engine = Engine(*([DB, _stops(n)] for n in range(1, 200)))
    with pytest.raises(DockerEngineError, match="^web keeps stopping.$"):
        asyncio.run(_of(engine)._install())
    assert times.now >= installing.CHECK_SECONDS


def test_an_app_that_stopped_once_while_its_database_began_is_fine(times):
    work = _of(Engine([DB, _stops(1)], [DB, _stops(2)], [DB, replace(RUNS, restarts=2)]))
    asyncio.run(work._install())
    assert "  db runs, web stopped with an error (1), started again 2 times" in work.log
    assert work.log[-1] == "✓ live at https://blog.example.com"


def test_an_app_that_ended_and_isnt_started_again_fails_at_once(times):
    with pytest.raises(DockerEngineError, match=r"^web stopped with an error \(3\).$"):
        asyncio.run(_of(Engine([DB, replace(RUNS, state="exited", exit_code=3)]))._install())
    assert times.now < installing.CHECK_SECONDS / 2


@pytest.mark.parametrize("parts", [
    [DB, replace(RUNS, health="starting")],
    # It stops for as long as its database isn't there.
    [replace(DB, health="starting"), _stops(4)],
])
def test_what_is_only_slow_is_left_alone(times, parts):
    work = _of(Engine(parts))
    asyncio.run(work._install())
    assert "! It is still starting, and goes on by itself. Look at the app's page in a minute." in work.log
    assert [s["state"] for s in work.steps.view()] == ["done"] * 4


@pytest.mark.parametrize("other, said", [
    (replace(DB, name="worker", state="exited", exit_code=1), "! worker stopped with an error (1)"),
    (replace(DB, name="worker", health="unhealthy"), "! worker runs, but its own check fails"),
])
def test_trouble_with_another_part_is_told_and_the_app_stays(times, other, said):
    work = _of(Engine([other, RUNS]))
    asyncio.run(work._install())
    assert said in work.log and not any("still starting" in line for line in work.log)


def test_an_app_caught_between_two_stops_fails_with_its_last_lines(times):
    """Docker just started it again, so it runs, and its own check hasn't said anything yet."""
    for health in ("starting", ""):
        again = [[DB, replace(RUNS, health=health, restarts=n // 4)] for n in range(400)]
        work = _of(Engine(*again))
        with pytest.raises(DockerEngineError, match="^web keeps stopping.$"):
            asyncio.run(work._install())
        asyncio.run(work._last_words())
        assert "→ the last lines of web:" in work.log and "→ the last lines of db:" not in work.log


def test_a_docker_that_hangs_ends_the_installation(monkeypatch):
    async def hangs(*_, **__):
        await asyncio.Event().wait()

    engine = Engine()
    engine.pull_images = hangs
    monkeypatch.setattr(installing, "PULL_SECONDS", 0.01)
    with pytest.raises(DockerEngineError, match="^The download took longer than 0 seconds.$"):
        asyncio.run(_of(engine)._install())
    engine = Engine()
    engine.how_it_stands = hangs
    for name, value in (("ANSWER_SECONDS", 0.01), ("CHECK_SECONDS", 0.05), ("LOOK_EVERY", 0)):
        monkeypatch.setattr(installing, name, value)
    work = _of(engine)
    asyncio.run(work._install())
    assert "! Docker doesn't say how it is. Look at the app's page in a minute." in work.log


def test_a_docker_that_says_nothing_takes_no_app_away(times):
    work = _of(Engine(DockerEngineError("no answer", 504)))
    asyncio.run(work._install())
    assert "! Docker doesn't say how it is. Look at the app's page in a minute." in work.log


def test_a_part_that_prepares_the_app_may_end(times):
    asyncio.run(_of(Engine([replace(DB, name="setup", state="exited"), RUNS]))._install())
    assert times.now < installing.CHECK_SECONDS / 2


# ── Through the panel ─────────────────────────────────────────────


@pytest.fixture
def panel(client, monkeypatch):
    """Ghost is installed as "blog" into a new project. ``engine`` is Docker."""
    people, engine = seed_people(client), Engine()
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    for name, value in (("STEADY_SECONDS", 0), ("LOOK_EVERY", 0.01), ("SAVE_EVERY", 0.01), ("CHECK_SECONDS", 0.05)):
        monkeypatch.setattr(installing, name, value)

    async def get_template(self, slug):
        return AppTemplate(slug=slug, name="Ghost", compose_b64=base64.b64encode(
            (COMPOSE + "      \n").replace("[SERVICE_FQDN_WEB]", "['P=${SERVICE_PASSWORD_DB}']").encode()
        ).decode())

    async def nothing(self, *_, **__):
        return []

    async def no_volumes(self):
        return {}

    monkeypatch.setattr("app.services.app_catalog.AppCatalog.get_template", get_template)
    monkeypatch.setattr(DockerEngine, "_all_volumes", no_volumes)
    for name in ("list_stacks", "names_in_use", "remove_stack"):
        monkeypatch.setattr(DockerEngine, name, nothing)
    for name in ("pull_images", "deploy_public_stack", "how_it_stands", "last_lines"):
        monkeypatch.setattr(
            DockerEngine, name, lambda self, *a, _name=name, **k: getattr(engine, _name)(*a, **k)
        )

    def install(**more):
        body = {"slug": "ghost", "name": "blog", "wait": False} | more
        return client.post("/api/v1/apps/install", json=body, headers=people.owner)

    def until(ended: str) -> dict:
        for _ in range(500):
            row = client.get(f"/api/v1/deploys/{state.id}", headers=people.owner).json()
            if row["status"] == ended:
                return row
        raise AssertionError(row)

    def page(project="my-blog") -> dict:
        found = client.get(f"/api/v1/console/projects/{project}/deployments/{state.id}", headers=people.owner)
        assert found.status_code == 200, found.text
        return found.json()

    state = SimpleNamespace(client=client, people=people, engine=engine, install=install, until=until, page=page, id="")
    return state


def _count(model) -> int:
    async def count():
        async with session_scope() as session:
            return len(list(await session.scalars(select(model))))

    return asyncio.run(count())


def test_it_answers_at_once_and_says_how_it_goes(panel):
    real = panel.engine.pull_images

    async def pull(project, compose, env, on_line):
        await real(project, compose, env, on_line)
        await on_line(f"the password is {env['SERVICE_PASSWORD_DB']}")
        while not panel.goes_on:
            await asyncio.sleep(0.01)

    panel.goes_on = False
    panel.engine.pull_images = pull
    began = panel.install(new_project="My Blog")
    assert began.status_code == 200, began.text
    said = began.json()
    assert (said["message"], said["project"], said["placed_in"]) == ("The installation has begun.", "blog", "my-blog")
    panel.id = said["deployment_id"]
    for _ in range(200):
        if "password is" in (now := panel.page())["log"]:
            break
    assert (now["status"], now["failure"]) == ("building", None)
    assert f"the password is {HIDDEN}" in now["log"]
    assert [(s["name"], s["state"]) for s in now["steps"]] == [
        ("prepare", "done"), ("download", "running"), ("start", "waiting"), ("check", "waiting"),
    ]
    # Nobody can change, remove, cancel or install it a second time meanwhile.
    owner = panel.people.owner
    busy = "blog is being installed. Try again when that is done."
    for answer in (
        panel.client.post("/api/v1/apps/blog/stop", headers=owner), panel.install(environment_id=said["environment_id"]),
    ):
        assert (answer.status_code, answer.json()["detail"]) == (409, busy)
    other = panel.client.post(
        "/api/v1/apps/install", json={"slug": "ghost", "name": "blog", "wait": False}, headers=panel.people.other
    )
    assert (other.status_code, other.json()["detail"]) == (409, "The name 'blog' is taken. Choose another name.")
    cancel = panel.client.post(f"/api/v1/console/projects/my-blog/deployments/{panel.id}/cancel", headers=owner)
    assert cancel.status_code == 409 and "can't be cancelled" in cancel.json()["detail"]
    [service] = panel.client.get("/api/v1/console/projects/my-blog", headers=owner).json()["services"]
    assert (service["busy"], service["coming"]) == ("deploying", {"deployment": panel.id, "canCancel": False})

    panel.goes_on = True
    panel.until("ready")
    done = panel.page()
    assert [s["state"] for s in done["steps"]] == ["done"] * 4 and done["liveAt"]
    assert done["message"] == "Installed from the marketplace" and not done["canRollBack"]


def test_the_steps_and_the_log_of_an_answer_are_of_one_moment(panel, monkeypatch):
    panel.id = panel.install(new_project="My Blog").json()["deployment_id"]
    panel.until("ready")
    ask = ConsoleService.preview_of

    async def and_more_is_saved(self, stack):
        """Between two questions of one page."""
        step = {"name": "prepare", "state": "failed", "seconds": 1.0, "line": 0}
        await installing.running.write_down(panel.id, ["the newest line"], steps=[step], status="error")
        return await ask(self, stack)

    monkeypatch.setattr(ConsoleService, "preview_of", and_more_is_saved)
    now = panel.page()
    assert (now["log"], now["status"], [s["state"] for s in now["steps"]]) == ("the newest line", "error", ["failed"])


def test_one_that_fails_stays_with_its_log_and_can_be_tried_again(panel):
    panel.engine.writes = {"up": ["Error: port is already allocated", DockerEngineError("port is already allocated", 502)]}
    panel.engine.looks = [[_stops(3)]]
    said = panel.install(new_project="My Blog").json()
    panel.id = said["deployment_id"]
    panel.until("error")
    failed = panel.page()
    assert failed["failure"] == {"title": "Docker couldn't start the app.", "advice": "The end of the log says why."}
    assert failed["log"].split("\n")[-5:] == [
        "Error: port is already allocated", "→ the last lines of web:", "  web | c1 says s3cret-password",
        "✗ port is already allocated", "→ what was started is removed from the server",
    ]
    assert _count(TenantResource) == 0
    owner = panel.people.owner
    [service] = panel.client.get("/api/v1/console/projects/my-blog", headers=owner).json()["services"]
    assert (service["busy"], service["origin"], [p["what"] for p in service["problems"]]) == (
        None, "template", ["Couldn't be started"],
    )

    panel.engine.writes, panel.engine.looks = {}, [[DB, RUNS]]
    again = panel.install(environment_id=said["environment_id"])
    assert again.status_code == 200, again.text
    panel.id = again.json()["deployment_id"]
    panel.until("ready")
    listed = panel.client.get("/api/v1/console/projects/my-blog/deployments?app=blog", headers=owner).json()
    assert [d["id"] for d in listed] == [panel.id]


def test_one_that_failed_can_be_removed(panel):
    panel.engine.writes = {"up": [DockerEngineError("no such image", 502)]}
    said = panel.install(new_project="My Blog").json()
    panel.id = said["deployment_id"]
    panel.until("error")
    there = "/api/v1/console/projects/my-blog"
    [service] = panel.client.get(there, headers=panel.people.owner).json()["services"]
    gone = panel.client.delete(f"{there}/services/{service['id']}?confirm=blog", headers=panel.people.owner)
    assert gone.status_code == 204, gone.text
    assert _count(WorkspaceApp) == 0
    assert panel.client.get("/api/v1/console/projects/my-blog", headers=panel.people.owner).json()["services"] == []


def test_what_is_refused_is_refused_at_once_and_leaves_no_project(panel):
    refused = panel.install(new_project="My Blog", name="a_next-b")
    assert refused.status_code == 422
    assert panel.client.get("/api/v1/console/projects", headers=panel.people.owner).json() == []
    assert _count(Deployment) == 0


def test_who_waits_hears_why_it_failed(panel):
    panel.engine.writes = {"up": [DockerEngineError("no such image", 502)]}
    said = panel.install(new_project="My Blog", wait=True)
    assert (said.status_code, said.json()["detail"]) == (
        502, "no such image. Its project 'my-blog' is there: try again in it.",
    )


def test_one_that_fails_outside_a_project_gives_its_name_back(panel):
    panel.engine.writes = {"up": [DockerEngineError("no such image", 502)]}
    said = panel.install()
    panel.id = said.json()["deployment_id"]
    assert panel.until("error")["error"] == "no such image"
    panel.engine.writes = {}
    body = {"slug": "ghost", "name": "blog"}
    assert panel.client.post("/api/v1/apps/install", json=body, headers=panel.people.other).status_code == 200


def test_the_log_doesnt_say_gone_while_docker_cant_remove_it(panel, monkeypatch):
    async def cant(self, *_, **__):
        raise DockerEngineError("no answer", 504)

    monkeypatch.setattr(DockerEngine, "remove_stack", cant)
    panel.engine.writes = {"up": [DockerEngineError("no such image", 502)]}
    panel.id = panel.install(new_project="My Blog").json()["deployment_id"]
    panel.until("error")
    assert panel.page()["log"].endswith("! Docker couldn't remove what was started yet. It is tried again every minute.")


def test_the_end_is_saved_when_the_database_was_busy(panel, monkeypatch):
    real, busy = installing.running.write_down, [OSError("locked")] * 2

    async def write_down(*args, **fields):
        if fields.get("status") == "error" and busy:
            raise busy.pop()
        await real(*args, **fields)

    monkeypatch.setattr(installing.running, "write_down", write_down)
    panel.engine.writes = {"up": [DockerEngineError("no such image", 502)]}
    panel.id = panel.install(new_project="My Blog").json()["deployment_id"]
    panel.until("error")
    assert busy == []


def test_a_panel_that_stops_while_the_end_is_saved_leaves_the_app(panel, monkeypatch):
    real, removed = Installation._is_ready, []

    async def saved_then_stopped(self):
        await real(self)
        raise asyncio.CancelledError

    async def remove_stack(self, *_, **__):
        removed.append(1)

    monkeypatch.setattr(DockerEngine, "remove_stack", remove_stack)
    monkeypatch.setattr(Installation, "_is_ready", saved_then_stopped)
    panel.id = panel.install(new_project="My Blog").json()["deployment_id"]
    panel.until("ready")
    assert removed == [] and _count(TenantResource) == 1
