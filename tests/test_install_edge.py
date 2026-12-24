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
elif args[0] in ("stop", "rename", "rm", "run"):
    all_ = state["containers"]
    if args[0] == "stop": all_[args[-1]]["status"] = "exited"
    elif args[0] == "rename": all_[args[-1]] = all_.pop(args[-2])
    elif args[0] == "rm": all_.pop(args[-1], None)
    else:
        all_[args[args.index("--name") + 1]] = {
            "network": state["network"], "status": os.environ.get("NEW_ROUTER", "running"), "log": "json-file 10m",
        }
    state["did"].append(" ".join(a for a in args if a != "--force")); save()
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
    elif "LogConfig" in template: print(c.get("log", "json-file 10m"))
    elif "PortBindings" in template: print("127.0.0.1:8090 10.0.0.5:80 ")
    elif "Config.Image" in template: print("router:mine")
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

    def run(network: str, *options: str, fails: str = "", new: str = "running", **containers) -> list[str]:
        everything = {name.replace("_", "-"): c for name, c in containers.items()}
        path.write_text(json.dumps({"network": network, "containers": everything, "did": []}))
        env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "FAKE_DOCKER": str(path), "NEW_ROUTER": new}
        done = subprocess.run(["bash", str(SCRIPT), *options], env=env, capture_output=True, text=True)
        assert (done.returncode != 0) is bool(fails), done.stdout + done.stderr
        assert fails in done.stderr
        run.said = done.stdout + done.stderr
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


ENDLESS = {"network": "now", "status": "running", "log": "json-file "}


def test_a_log_without_a_limit_is_only_reported(repair):
    assert repair("now", tetra_caddy=ENDLESS) == ["start tetra-caddy"]
    assert "--renew" in repair.said


def test_renew_makes_the_router_anew_as_it_was(repair):
    did = repair("now", "--renew", tetra_caddy=ENDLESS)
    assert did[:2] == ["stop tetra-caddy", "rename tetra-caddy tetra-caddy-before"]
    assert "max-size=10m" in did[2] and "-p 127.0.0.1:8090:80 -p 10.0.0.5:80:80" in did[2]
    assert did[2].endswith("router:mine docker-proxy") and len(did) == 3


def test_renew_leaves_a_router_with_a_limit_alone(repair):
    assert repair("now", "--renew", tetra_caddy={"network": "now", "status": "running"}) == ["start tetra-caddy"]


def test_the_old_router_comes_back_when_the_new_one_fails(repair):
    did = repair("now", "--renew", tetra_caddy=ENDLESS, new="exited", fails="the old one is back")
    assert did[3:] == ["rm tetra-caddy", "rename tetra-caddy-before tetra-caddy", "start tetra-caddy"]
