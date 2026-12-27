"""The panel against a real Docker: GitHub's machines run this (`real-docker` in ci.yml).

Needs Linux, where the host reaches containers by their address. It starts the panel as a server
does, deploys a small app from Git, and stops the panel at the worst moment.
"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("TETRA_REAL_DOCKER") != "1", reason="needs a Docker that it may fill with tests"
)

APP = "shop-real-docker"
ROOT = Path(__file__).parent.parent
PORT = 8098
WHO = {"email": "admin@example.com", "password": "supersecurepassword"}
# httpd doesn't stop when asked, so Docker takes ten seconds to replace it. Time to pull the plug.
DOCKERFILE = """FROM busybox:1.36
VOLUME /data
COPY index.html /www/index.html
EXPOSE 8000
CMD {command}
"""
RUNS = '["httpd", "-f", "-p", "8000", "-h", "/www"]'


def docker(*args: str) -> str:
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True).stdout.strip()


def containers(stack: str) -> list[dict]:
    ids = docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={stack}").split()
    return json.loads(docker("inspect", *ids)) if ids else []


def copies() -> list[str]:
    names = docker("ps", "-a", "--format", '{{.Label "com.docker.compose.project"}}').split()
    return [name for name in names if name.startswith(f"{APP}_next")]


def volumes() -> set[str]:
    return set(docker("volume", "ls", "-q").split())


def visitors_see() -> str:
    running = [c for c in containers(APP) if c["State"]["Running"]]
    assert len(running) == 1, f"{len(running)} of {len(containers(APP))} containers run"
    address = next(n["IPAddress"] for n in running[0]["NetworkSettings"]["Networks"].values() if n["IPAddress"])
    return httpx.get(f"http://{address}:8000/", timeout=5).text.strip()


class Panel:
    def __init__(self, folder: Path, **settings: str) -> None:
        self.folder = folder
        self.settings = settings
        self.process: subprocess.Popen | None = None
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{PORT}/api/v1", timeout=30)

    def env(self) -> dict[str, str]:
        return {
            **os.environ,
            "APP_ENV": "staging",
            "APP_SECRET": "a-secret-for-this-test-only",
            "DATABASE_URL": f"sqlite+aiosqlite:///{self.folder}/panel.db",
            "SCHEDULER_ENABLED": "false",
            "ENABLE_PROVIDER_ACTIONS": "true",
            "ALLOWED_HOSTS_RAW": "127.0.0.1,localhost",
            "XDG_CONFIG_HOME": str(self.folder / "settings"),
            **self.settings,
        }

    def start(self) -> None:
        # In a file, because the panel doesn't pass variables for git on to it.
        settings = self.folder / "settings"
        (settings / "git").mkdir(parents=True, exist_ok=True)
        (settings / "git" / "config").write_text(
            f'[url "file://{self.folder}/acme/"]\n\tinsteadOf = https://github.com/acme/\n'
        )
        # A group of its own, like the service's: what it started can be stopped with it.
        self.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT), "--log-level", "warning"],
            cwd=ROOT, env=self.env(), start_new_session=True,
        )
        for _ in range(120):
            try:
                if httpx.get(f"http://127.0.0.1:{PORT}/health", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        answer = self.http.post("/auth/login", json=WHO)
        answer.raise_for_status()
        self.http.headers["Authorization"] = f"Bearer {answer.json()['token']}"

    def stop(self, how: signal.Signals) -> None:
        """As systemd does with KillMode=mixed: ask the panel, then end whatever it left behind."""
        assert self.process
        self.process.send_signal(how)
        self.process.wait(timeout=60)
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def send(self, method: str, path: str, **more) -> dict:
        answer = self.http.request(method, path, **more)
        assert answer.is_success, f"{path}: {answer.text}"
        return answer.json()

    def deployment(self, deployment_id: str) -> dict:
        return self.send("GET", f"/deploys/{deployment_id}")

    def wait(self, deployment_id: str, seconds: float = 240) -> dict:
        until = time.monotonic() + seconds
        while (row := self.deployment(deployment_id))["status"] in ("queued", "building"):
            assert time.monotonic() < until, row
            time.sleep(0.5)
        return row


@pytest.fixture
def panel(tmp_path):
    panel = Panel(tmp_path)
    panel.start()
    yield panel
    if panel.process and panel.process.poll() is None:
        panel.stop(signal.SIGKILL)
    for stack in {APP, f"{APP}_domains", *copies()}:
        subprocess.run(["docker", "compose", "-p", stack, "down", "--volumes"], check=False)


def commit(folder: Path, says: str, command: str = RUNS) -> None:
    code = folder / "acme" / "shop"
    code.mkdir(parents=True, exist_ok=True)
    git = ["git", "-C", str(code), "-c", "user.name=Ada Lind", "-c", "user.email=ada@git.example"]
    if not (code / ".git").exists():
        subprocess.run([*git, "init", "--quiet", "--initial-branch=main"], check=True)
    (code / "Dockerfile").write_text(DOCKERFILE.format(command=command))
    (code / "index.html").write_text(says + "\n")
    subprocess.run([*git, "add", "--all"], check=True)
    subprocess.run([*git, "commit", "--quiet", "--message", says], check=True)


def test_versions_replace_each_other_and_a_restart_in_between_is_survived(panel, tmp_path):
    before = volumes()
    commit(tmp_path, "one")
    first = panel.send("POST", "/deploys/git", json={
        "git_url": "https://github.com/acme/shop", "ref": "main", "name": APP, "port": 8000,
    })["deployment_id"]
    row = panel.wait(first)
    assert row["status"] == "ready", row
    assert visitors_see() == "one"
    assert copies() == []
    assert len(volumes() - before) == 1, "only the app's own volume is left"

    # One that stops right away never reaches visitors.
    commit(tmp_path, "broken", '["sh", "-c", "echo no database; exit 1"]')
    row = panel.wait(panel.send("POST", f"/deploys/{APP}/redeploy", json={})["deployment_id"])
    assert (row["status"], row["error"]) == ("error", "The new version stopped right after it started.")
    assert "no database" in row["log"]
    assert visitors_see() == "one"
    assert copies() == []

    for says, how in (("two", signal.SIGTERM), ("three", signal.SIGKILL)):
        commit(tmp_path, says)
        latest = panel.send("POST", f"/deploys/{APP}/redeploy", json={})["deployment_id"]
        until = time.monotonic() + 240
        while not any(s["name"] == "live" and s["state"] == "running" for s in panel.deployment(latest)["steps"]):
            assert time.monotonic() < until and panel.deployment(latest)["status"] == "building", panel.deployment(latest)
            time.sleep(0.1)
        time.sleep(1)  # Docker is stopping the old version now.
        panel.stop(how)
        panel.start()
        row = panel.wait(latest)
        assert row["status"] == "ready", row
        assert "the panel restarted here, going on" in row["log"]
        assert visitors_see() == says
        assert copies() == []

    row = panel.wait(panel.send("POST", f"/deploys/{first}/rollback")["deployment_id"])
    assert row["status"] == "ready", row
    assert visitors_see() == "one"

    panel.send("DELETE", f"/apps/{APP}", params={"volumes": True})
    assert containers(APP) == []
    assert volumes() <= before


# ── Own domains, with the real router ─────────────────────────────────────

ROUTER = {"EDGE_CONTAINER": "tetra-caddy-test", "EDGE_NETWORK": "tetra-edge-test"}
# Asked for "TXT name", it prints what the test put into the file "TXT-name".
DIG = """#!/bin/sh
while [ $# -gt 2 ]; do shift; done
cat "{folder}/$1-$2" 2>/dev/null || true
"""


def install_router(*options: str) -> None:
    subprocess.run(
        [str(ROOT / "scripts" / "install-edge.sh"), *options], check=True,
        env={**os.environ, **ROUTER, **({} if options else {"EDGE_LISTEN": "127.0.0.1:8097"})},
    )


@pytest.fixture
def dns(tmp_path) -> Path:
    folder = tmp_path / "dns"
    folder.mkdir()
    (folder / "dig").write_text(DIG.format(folder=folder))
    (folder / "dig").chmod(0o755)
    return folder


def browse(host: str) -> str:
    try:
        return httpx.get("http://127.0.0.1:8097/", headers={"Host": host}, timeout=5).text.strip()
    except httpx.HTTPError as exc:
        return f"({type(exc).__name__})"


def opens(host: str, says: str, seconds: float = 60) -> None:
    until = time.monotonic() + seconds
    while (seen := browse(host)) != says:
        assert time.monotonic() < until, f"{host} says {seen!r}, not {says!r}"
        time.sleep(0.3)


@pytest.fixture
def router():
    install_router()
    yield
    subprocess.run(["docker", "rm", "--force", "--volumes", ROUTER["EDGE_CONTAINER"]], check=False)
    subprocess.run(["docker", "network", "rm", ROUTER["EDGE_NETWORK"]], check=False)


def test_own_domains_come_and_go_without_touching_the_app(router, dns, tmp_path):
    panel = Panel(
        tmp_path, **ROUTER, APPS_BASE_DOMAIN="apps.example", PATH=f"{dns}:{os.environ['PATH']}"
    )
    panel.start()
    try:
        _come_and_go(panel, dns, tmp_path)
    finally:
        if panel.process and panel.process.poll() is None:
            panel.stop(signal.SIGKILL)
        for stack in {APP, f"{APP}_domains", *copies()}:
            subprocess.run(["docker", "compose", "-p", stack, "down", "--volumes"], check=False)


def alone(app: dict) -> None:
    """A container of another app can't open this one, by name or by address."""
    address = app["NetworkSettings"]["Networks"][f"{APP}_default"]["IPAddress"]
    subprocess.run(["docker", "network", "create", "tetra-other-test"], check=True)
    try:
        for target in (app["Name"].lstrip("/"), address):
            tried = subprocess.run(
                ["docker", "run", "--rm", "--network", "tetra-other-test", "--entrypoint", "wget",
                 "caddy:2-alpine", "-q", "-T", "5", "-O", "-", f"http://{target}:8000/"],
                capture_output=True, text=True, check=False,
            )
            assert tried.returncode not in (0, 125, 126, 127), (target, tried.stdout, tried.stderr)
    finally:
        subprocess.run(["docker", "network", "rm", "tetra-other-test"], check=False)


def _counted(panel: Panel) -> None:
    """What the router served at the app's own address and at its own domains is counted from the
    router's log, which holds nothing of what follows a question mark."""
    for host in (f"{APP}.apps.example", "www.acme.example"):
        httpx.get("http://127.0.0.1:8097/menu?email=zoe@new.example", headers={
            "Host": host, "User-Agent": "Mozilla/5.0 Firefox/140.0", "Referer": "https://news.example/?q=zoe",
        }, timeout=5)
    log = subprocess.run(
        ["docker", "logs", ROUTER["EDGE_CONTAINER"]], capture_output=True, text=True, check=True
    )
    lines = [line for line in (log.stdout + log.stderr).splitlines() if "http.log.access" in line]
    assert [line for line in lines if "/menu" in line], "the router doesn't write down requests"
    assert "zoe" not in "".join(lines)
    # What the scheduler does each minute, in a panel with its plugins. It is off here.
    subprocess.run(
        [sys.executable, "-c",
         "import asyncio, app.main; from app.modules.analytics.counting import count_new; "
         "app.main.create_app(); asyncio.run(count_new())"],
        cwd=ROOT, env=panel.env(), check=True,
    )
    seen = panel.send("GET", f"/apps/{APP}/analytics")
    # One at each address at least, and before that the test opened them until they answered.
    assert seen["counted"] is True and seen["summary"]["requests"] >= 5, seen
    assert seen["summary"]["bytes"] > 0


def _come_and_go(panel: Panel, dns: Path, folder: Path) -> None:
    def connect(hostname: str) -> str:
        added = panel.send("POST", "/domains", json={"project": APP, "hostname": hostname})
        (dns / f"TXT-{added['txt_name']}").write_text(f'"{added["txt_value"]}"\n')
        panel.send("POST", f"/domains/{added['id']}/verify")
        return added["id"]

    commit(folder, "one")
    row = panel.wait(panel.send("POST", "/deploys/git", json={
        "git_url": "https://github.com/acme/shop", "ref": "main", "name": APP, "port": 8000,
    })["deployment_id"])
    assert row["status"] == "ready", row
    assert "visitors can't" not in row["log"]
    opens(f"{APP}.apps.example", "one")

    # No app is on a network that other apps are on.
    (app,) = containers(APP)
    assert set(app["NetworkSettings"]["Networks"]) == {f"{APP}_default"}
    alone(app)

    (before,) = containers(APP)
    first = connect("www.acme.example")
    opens("www.acme.example", "one")
    connect("acme.example")
    opens("acme.example", "one")
    opens("www.acme.example", "one")
    (after,) = containers(APP)
    assert (after["Id"], after["State"]["StartedAt"]) == (before["Id"], before["State"]["StartedAt"])
    _counted(panel)

    commit(folder, "two")
    row = panel.wait(panel.send("POST", f"/deploys/{APP}/redeploy", json={})["deployment_id"])
    assert row["status"] == "ready", row
    for host in (f"{APP}.apps.example", "www.acme.example", "acme.example"):
        opens(host, "two")

    panel.send("DELETE", f"/domains/{first}")
    opens("www.acme.example", "")
    opens("acme.example", "two")

    # The router stopped and its network was lost, as after a restart of Docker.
    assert panel.send("GET", "/domains/routing")["works"] is True
    docker("stop", ROUTER["EDGE_CONTAINER"])
    assert panel.send("GET", "/domains/routing")["works"] is False
    docker("network", "disconnect", "--force", ROUTER["EDGE_NETWORK"], ROUTER["EDGE_CONTAINER"])
    docker("network", "rm", ROUTER["EDGE_NETWORK"])
    install_router()
    opens("acme.example", "two")
    # One from before its log had a limit is made anew, on the same addresses.
    docker("rm", "--force", ROUTER["EDGE_CONTAINER"])
    docker(
        "run", "-d", "--name", ROUTER["EDGE_CONTAINER"], "--network", ROUTER["EDGE_NETWORK"],
        "--log-driver", "json-file", "-p", "127.0.0.1:8097:80", "-v", "/var/run/docker.sock:/var/run/docker.sock:ro",
        "lucaslorentz/caddy-docker-proxy:alpine", "docker-proxy",
    )
    install_router("--renew")
    docker("rm", f"{ROUTER['EDGE_CONTAINER']}-before")
    opens("acme.example", "two")
    # A router made anew is on no app's network until the script connects it.
    docker("rm", "--force", ROUTER["EDGE_CONTAINER"])
    install_router()
    opens("acme.example", "two")
    assert panel.send("GET", "/domains/routing")["works"] is True
    commit(folder, "three")
    row = panel.wait(panel.send("POST", f"/deploys/{APP}/redeploy", json={})["deployment_id"])
    assert row["status"] == "ready", row
    opens("acme.example", "three")

    panel.send("DELETE", f"/apps/{APP}", params={"volumes": True})
    assert containers(f"{APP}_domains") == []
    assert panel.send("GET", "/domains") == []
