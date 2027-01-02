"""Starting CrowdSec, sending it the router's log, and what happens when it doesn't answer."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import yaml
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import AttackWatch, PluginSwitch
from app.modules.crowdsec import watching
from app.modules.crowdsec.engine import IMAGE, KEY_HEADER, CrowdSec, stack
from app.services.docker_engine import DockerEngineError
from app.services.http import ProviderAPIError
from app.services.stack_names import is_cleared_away

# Long ago, because lines from the future aren't believed.
NOON = datetime(2026, 12, 2, 12, tzinfo=UTC)
AT = "%Y-%m-%dT%H:%M:%S"


class Docker:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.started: list[str] = []
        self.removed: list[tuple[str, bool]] = []
        self.fails = ""
        self.restarted: list[str] = []

    def asked(self, when: datetime, path="/", address="198.51.100.9") -> None:
        line = json.dumps({
            "ts": when.timestamp(), "logger": "http.log.access.log0", "status": 404,
            "request": {"remote_ip": "172.18.0.1", "method": "GET", "proto": "HTTP/1.1", "host": "shop.apps.example",
                        "uri": path, "headers": {"X-Forwarded-For": [address]}},
        })
        self.lines.append(f"{when.strftime(AT)}.{len(self.lines):09d}Z {line}")

    async def container_log(self, container, *, since=""):
        if self.fails == "log":
            raise DockerEngineError(message="no such container", code=502)
        return "\n".join(line for line in self.lines if line.split(" ")[0] >= since)

    async def gateways_of(self, container):
        return {"172.18.0.1"}

    async def restart_stack(self, project):
        self.restarted.append(project)

    async def deploy_stack(self, project, compose_yaml, env=None):
        if self.fails == "start":
            raise DockerEngineError(message="no space left on device (docker exit 1)", code=502)
        self.started.append(compose_yaml)

    async def remove_stack(self, project, *, volumes=False):
        self.removed.append((project, volumes))


class Engine:
    """CrowdSec, as the panel sees it."""

    def __init__(self) -> None:
        self.parts: list[list[str]] = []
        self.alerts: list[dict] = []
        self.down = False
        self.full_after: int | None = None
        self.refuses = ""

    def __call__(self, password, feed_key):
        return self

    async def feed(self, lines):
        if self.down or (self.full_after is not None and len(self.parts) >= self.full_after):
            raise ProviderAPIError(service="CrowdSec", message="CrowdSec request failed.")
        if self.refuses and any(self.refuses in line for line in lines):
            raise ProviderAPIError(service="CrowdSec", message="body size exceeds", status_code=413)
        self.parts.append(lines)

    async def attacks_since(self, seconds):
        if self.down:
            raise ProviderAPIError(service="CrowdSec", message="CrowdSec request failed.")
        return self.alerts

    @property
    def paths(self) -> list[str]:
        return [json.loads(line)["request"]["uri"] for part in self.parts for line in part]


@pytest.fixture
def server(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "edge_network", "tetra-edge")
    monkeypatch.setattr(get_settings(), "apps_base_domain", "apps.example")
    return Docker(), Engine()


def change(**values) -> None:
    async def inside():
        async with session_scope() as session:
            await watching.want(session, True, NOON)
            row = await session.get(AttackWatch, 1)
            for name, value in values.items():
                setattr(row, name, value)

    asyncio.run(inside())


def row() -> AttackWatch | None:
    async def inside():
        async with session_scope() as session:
            return await session.get(AttackWatch, 1)

    return asyncio.run(inside())


def after(server, minutes=0) -> None:
    docker, engine = server
    asyncio.run(watching.one_round(NOON + timedelta(minutes=minutes), docker, engine))


# ── How it is started ────────────────────────────────────────────────────


def test_it_gets_nothing_of_the_server():
    made = yaml.safe_load(stack(get_settings(), "pa$$word", "ke$y"))
    (service,) = made["services"].values()
    assert service["image"] == IMAGE == "crowdsecurity/crowdsec:v1.8.3"
    assert all(port.startswith("127.0.0.1:") for port in service["ports"])
    assert {v.split(":")[0] for v in service["volumes"]} == set(made["volumes"])
    assert "docker.sock" not in json.dumps(made)
    assert not {"privileged", "network_mode", "cap_add", "devices", "pid"} & set(service)
    assert service["mem_limit"] == "512m"
    assert service["environment"]["DISABLE_ONLINE_API"] == "true"
    # Compose takes two for one, and a single one for a variable.
    assert service["environment"]["AGENT_PASSWORD"] == "pa$$$$word"
    log = yaml.safe_load(service["environment"]["TETRA_LOG"].replace("$$", "$"))
    assert (log["source"], log["use_time_machine"], log["headers"]) == ("http", True, {KEY_HEADER: "ke$y"})


def test_no_app_can_have_its_name():
    assert is_cleared_away("tetra-crowdsec")


def test_nothing_happens_until_somebody_wants_it(server):
    after(server)
    docker, engine = server
    assert (docker.started, docker.removed, engine.parts) == ([], [], [])


def test_it_starts_once_and_again_for_a_new_version(server, monkeypatch):
    docker, _ = server
    change()
    after(server)
    after(server, 1)
    assert len(docker.started) == 1
    monkeypatch.setattr("app.modules.crowdsec.engine.IMAGE", "crowdsecurity/crowdsec:v9")
    after(server, 2)
    assert len(docker.started) == 2 and "crowdsec:v9" in docker.started[1]


def test_it_is_started_again_when_it_doesnt_answer(server):
    docker, engine = server
    change()
    after(server)
    engine.down = True
    after(server, 1)
    assert len(docker.started) == 2


def test_one_that_hangs_is_restarted_but_not_while_it_starts(server):
    docker, engine = server
    change()
    engine.down = True
    for minutes in range(1, 10):
        after(server, minutes)
    assert docker.restarted == []
    for minutes in range(10, 19):
        after(server, minutes)
    assert docker.restarted == ["tetra-crowdsec"]
    for minutes in range(19, 24):
        after(server, minutes)
    assert len(docker.restarted) == 2


def test_switched_off_and_on_it_begins_anew(server):
    docker, engine = server
    change()
    after(server)

    def switch(enabled: bool) -> None:
        async def inside():
            async with session_scope() as session:
                switched = await session.scalar(select(PluginSwitch).where(PluginSwitch.plugin_key == "crowdsec"))
                if switched is None:
                    session.add(switched := PluginSwitch(plugin_key="crowdsec", tenant_id="", changed_by="x"))
                switched.enabled = enabled

        asyncio.run(inside())

    switch(False)
    after(server, 1)
    docker.asked(NOON + timedelta(days=3, minutes=-5), "/while-it-was-off")
    switch(True)
    engine.down = True
    after(server, 3 * 24 * 60)
    began = row()
    assert watching.aware(began.wanted_at) == NOON + timedelta(days=3) and not began.told
    engine.down = False
    docker.asked(NOON + timedelta(days=3, seconds=5), "/now")
    after(server, 3 * 24 * 60 + 1)
    assert engine.paths == ["/now"]


@pytest.mark.parametrize("how", ["unwanted", "switched off"])
def test_it_stops_and_keeps_its_data(server, how):
    docker, engine = server
    change()
    after(server)

    async def stop():
        async with session_scope() as session:
            if how == "unwanted":
                await watching.want(session, False, NOON)
            else:
                session.add(PluginSwitch(plugin_key="crowdsec", tenant_id="", enabled=False, changed_by="x"))

    asyncio.run(stop())
    docker.asked(NOON, "/later")
    after(server, 1)
    after(server, 2)
    assert docker.removed == [("tetra-crowdsec", False)]
    assert engine.parts == []


# ── The log ──────────────────────────────────────────────────────────────


def test_it_gets_what_was_written_since_it_was_wanted_and_each_line_once(server):
    docker, engine = server
    docker.asked(NOON - timedelta(minutes=5), "/before")
    change()
    docker.asked(NOON + timedelta(seconds=10), "/one")
    docker.asked(NOON + timedelta(seconds=20), "/nobody", address="10.0.0.1")
    after(server, 1)
    docker.asked(NOON + timedelta(seconds=70), "/two")
    after(server, 2)
    after(server, 3)
    assert engine.paths == ["/one", "/two"]
    assert watching.aware(row().seen_at) == NOON + timedelta(minutes=3)


def test_what_it_didnt_take_is_sent_again(server):
    docker, engine = server
    change()
    for n in range(watching.PART * 2 + 1):
        docker.asked(NOON + timedelta(seconds=1), f"/{n}")
    engine.full_after = 1
    after(server, 1)
    assert len(engine.parts) == 1 and row().seen_at is None
    engine.full_after = None
    after(server, 2)
    assert engine.paths == [f"/{n}" for n in range(watching.PART * 2 + 1)]
    assert row().problem == ""


def test_a_line_that_it_refuses_doesnt_keep_the_others_back(server):
    docker, engine = server
    change()
    engine.refuses = "/bad"
    for n in range(20):
        docker.asked(NOON + timedelta(seconds=1), "/bad" if n == 7 else f"/{n}")
    after(server, 1)
    assert sorted(engine.paths) == sorted(f"/{n}" for n in range(20) if n != 7)
    assert row().problem == ""


def test_a_part_is_never_larger_than_it_takes(server, monkeypatch):
    docker, engine = server
    change()
    monkeypatch.setattr(watching, "PART_BYTES", 2000)
    for n in range(50):
        docker.asked(NOON + timedelta(seconds=1), f"/{n}")
    after(server, 1)
    assert len(engine.paths) == 50
    assert all(len("\n".join(part).encode()) <= 2000 for part in engine.parts)


def test_after_a_long_time_without_it_only_the_last_hour_is_sent(server):
    docker, engine = server
    change()
    docker.asked(NOON + timedelta(minutes=1), "/old")
    docker.asked(NOON + timedelta(minutes=100), "/new")
    after(server, 120)
    assert engine.paths == ["/new"]


@pytest.mark.parametrize("fails", ["start", "log"])
def test_when_docker_refuses_the_reason_is_kept_and_the_next_round_tries_again(server, fails):
    docker, _ = server
    change()
    docker.fails = fails
    after(server, 1)
    assert row().problem
    assert row().seen_at is None
    docker.fails = ""
    after(server, 2)
    assert row().problem == "" and row().seen_at is not None


def test_a_round_that_takes_long_has_none_beside_it(client, monkeypatch):
    began = []

    async def long(*_):
        began.append(1)
        await asyncio.sleep(30)

    monkeypatch.setattr(watching, "one_round", long)

    async def inside():
        watching.tick(NOON)
        await asyncio.sleep(0)
        watching.tick(NOON + timedelta(minutes=1))
        await asyncio.sleep(0)
        await watching.stop()

    asyncio.run(inside())
    assert began == [1]


# ── What is said to it ───────────────────────────────────────────────────


def test_what_is_said_to_it():
    asked: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        if request.url.path == "/v1/watchers/login":
            return httpx.Response(200, json={"code": 200, "token": "jwt"})
        return httpx.Response(200, json=None) if request.url.path == "/v1/alerts" else httpx.Response(200, text="OK")

    crowdsec = CrowdSec(get_settings(), "secret", "key", httpx.MockTransport(answer))
    asyncio.run(crowdsec.feed(['{"a": 1}', '{"b": 2}']))
    assert asyncio.run(crowdsec.attacks_since(3600)) == []
    sent, login, alerts = asked
    assert str(sent.url) == "http://127.0.0.1:8095/log"
    assert sent.content == b'{"a": 1}\n{"b": 2}' and sent.headers[KEY_HEADER] == "key"
    assert json.loads(login.content) == {"machine_id": "tetra", "password": "secret", "scenarios": []}
    assert alerts.headers["authorization"] == "Bearer jwt"
    assert dict(alerts.url.params) == {"since": "3600s", "limit": "0", "with_decisions": "false"}
