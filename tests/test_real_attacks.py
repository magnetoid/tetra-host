"""A real CrowdSec behind the real router: whom it finds, and on which app."""

import os
import signal
import subprocess
import sys
import time

import httpx
import pytest

from tests.test_real_docker import APP, ROOT, ROUTER, Panel, commit, containers, opens, router  # noqa: F401

pytestmark = pytest.mark.skipif(
    os.environ.get("TETRA_REAL_DOCKER") != "1", reason="needs a Docker that it may fill with tests"
)

HOST = f"{APP}.apps.example"
# What the scheduler does each minute, in a panel with its plugins. It is off here.
ROUND = """
import asyncio, app.main
from app.config import get_settings
from app.modules.crowdsec import engine, watching
from app.services.docker_engine import DockerEngine
from app.times import utc_now
app.main.create_app()
asyncio.run(watching.one_round(utc_now(), DockerEngine(), lambda *keys: engine.CrowdSec(get_settings(), *keys)))
"""


def a_round(panel: Panel) -> dict:
    subprocess.run([sys.executable, "-c", ROUND], cwd=ROOT, env=panel.env(), check=True)
    return panel.send("GET", "/admin/security")


def what_it_says() -> str:
    return subprocess.run(
        ["docker", "compose", "-p", "tetra-crowdsec", "logs", "--tail", "80"],
        capture_output=True, text=True, check=False,
    ).stdout


def scan(visitor: str, claims: str) -> None:
    """Asks for files that attackers look for, and says to be somebody else."""
    for path in ("/.env", "/.git/config", "/.aws/credentials", "/config.json", "/wp-config.php.bak", "/id_rsa"):
        httpx.get(f"http://127.0.0.1:8097{path}?key=zoe", timeout=5, headers={
            "Host": HOST, "User-Agent": "Mozilla/5.0", "Cf-Connecting-Ip": claims,
            "X-Forwarded-For": f"{claims}, {visitor}",
        })
    for i in range(30):
        httpx.get(f"http://127.0.0.1:8097/nothing-{i}", timeout=5, headers={
            "Host": HOST, "User-Agent": "Mozilla/5.0", "Cf-Connecting-Ip": claims,
            "X-Forwarded-For": f"{claims}, {visitor}",
        })


def test_a_scan_is_found_on_its_app_and_nobody_else_is_blamed(router, tmp_path):  # noqa: F811
    panel = Panel(tmp_path, **ROUTER, APPS_BASE_DOMAIN="apps.example")
    panel.start()
    try:
        commit(tmp_path, "one")
        row = panel.wait(panel.send("POST", "/deploys/git", json={
            "git_url": "https://github.com/acme/shop", "ref": "main", "name": APP, "port": 8000,
        })["deployment_id"])
        assert row["status"] == "ready", row
        opens(HOST, "one")

        panel.send("PUT", "/admin/security", json={"wanted": True})
        until = time.monotonic() + 300
        while not containers("tetra-crowdsec"):  # The panel's own first round starts it.
            assert time.monotonic() < until, panel.send("GET", "/admin/security")
            time.sleep(2)
        while (watch := a_round(panel))["state"] != "watching":
            if time.monotonic() > until:
                pytest.fail(f"{watch}\n{what_it_says()}")
            time.sleep(5)

        scan("203.0.113.24", claims="198.51.100.7")
        until = time.monotonic() + 120
        while not (found := panel.send("GET", "/console/security/attacks"))["attacks"]:
            watch = a_round(panel)
            if time.monotonic() > until:
                pytest.fail(f"{watch}\n{what_it_says()}")
            time.sleep(5)
        assert {a["address"] for a in found["attacks"]} == {"203.0.113.24"}
        assert {a["target"]["host"] for a in found["attacks"]} == {HOST}
        assert {a["target"]["app"] for a in found["attacks"]} == {APP}
        seen = panel.send("GET", "/console/security/attacks/from/203.0.113.24")
        assert "zoe" not in str(seen)
        opens(HOST, "one")  # Nobody is blocked.

        panel.send("PUT", "/admin/security", json={"wanted": False})
        until = time.monotonic() + 60
        while containers("tetra-crowdsec"):
            assert time.monotonic() < until
            time.sleep(1)
        assert panel.send("GET", "/console/security/attacks")["attacks"]
    finally:
        if panel.process and panel.process.poll() is None:
            panel.stop(signal.SIGKILL)
        for stack in (APP, "tetra-crowdsec"):
            subprocess.run(["docker", "compose", "-p", stack, "down", "--volumes"], check=False)
