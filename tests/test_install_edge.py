"""Repairing the router brings the apps back to it, not only the router. Docker is a script here."""

import json
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "install-edge.sh"
FAKE = """#!/usr/bin/env python3
import json, os, sys
args, path = sys.argv[1:], os.environ["FAKE_DOCKER"]
state = json.load(open(path))
def save():
    json.dump(state, open(path, "w"))
if args[:2] == ["network", "inspect"]:
    if not state["network"]: sys.exit(1)
    print(state["network"])
elif args[:2] == ["network", "create"]:
    state["network"] = "new"; save()
elif args[:2] == ["network", "disconnect"]:
    state["containers"][args[-1]]["network"] = ""; save()
    state["did"].append(" ".join(["disconnect", args[-1]])); save()
elif args[:2] == ["network", "connect"]:
    state["containers"][args[-1]]["network"] = state["network"]
    state["did"].append(" ".join(["connect", args[-1]])); save()
elif args[0] == "start":
    state["containers"][args[-1]]["status"] = "running"
    state["did"].append(" ".join(["start", args[-1]])); save()
elif args[0] == "ps":
    assert "--all" in args and "label=tetra" in args
    print("\\n".join(n for n in state["containers"] if n != "tetra-caddy"))
elif args[:2] == ["container", "inspect"]:
    c = state["containers"].get(args[-1])
    if c is None: sys.exit(1)
    template = args[args.index("-f") + 1] if "-f" in args else ""
    if "NetworkID" in template: print(c["network"])
    elif "NetworkMode" in template: print(c.get("mode", "blog_default"))
    elif "State.Error" in template: print(c["status"] + " " + c.get("error", ""))
    elif "State.Running" in template: print("true false" if c["status"] == "running" else "false false")
elif args[0] == "logs": pass
else: sys.exit("unexpected: " + " ".join(args))
"""


@pytest.fixture
def repair(tmp_path):
    docker = tmp_path / "docker"
    docker.write_text(FAKE)
    docker.chmod(0o755)
    path = tmp_path / "state.json"

    def run(network: str, **containers) -> list[str]:
        everything = {name.replace("_", "-"): c for name, c in containers.items()}
        path.write_text(json.dumps({"network": network, "containers": everything, "did": []}))
        env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "FAKE_DOCKER": str(path)}
        done = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr
        return json.loads(path.read_text())["did"]

    return run


def test_apps_follow_the_router_to_the_new_network(repair):
    did = repair(
        "",
        tetra_caddy={"network": "old", "status": "exited"},
        runs={"network": "old", "status": "running"},
        failed={"network": "old", "status": "exited", "error": "network old not found"},
        stopped_by_hand={"network": "old", "status": "exited"},
        route={"network": "", "status": "running", "mode": "none"},
    )
    assert did == [
        "disconnect tetra-caddy", "connect tetra-caddy", "start tetra-caddy",
        "disconnect runs", "connect runs",
        "disconnect failed", "connect failed", "start failed",
        # Somebody stopped it on purpose. It works when they start it again.
        "disconnect stopped-by-hand", "connect stopped-by-hand",
    ]


def test_nothing_happens_when_nothing_is_wrong(repair):
    did = repair(
        "now",
        tetra_caddy={"network": "now", "status": "running"},
        app={"network": "now", "status": "running"},
        route={"network": "", "status": "running", "mode": "none"},
    )
    assert did == ["start tetra-caddy"]
