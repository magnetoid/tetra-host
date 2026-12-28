"""Immutable Docker identities for fresh, isolated PostgreSQL trials."""
import asyncio
import json
import re
from typing import Any

import yaml
from sqlalchemy import select, update

from app.models.import_run import IMPORT_STAGED, ImportRun
from app.modules.importers.compose import TRIAL_NETWORK
from app.services.docker_engine import DockerEngineError

KEY = "private_trial_v1"
RUN = "tetra.import.run"
TENANT = "tetra.import.tenant"
PROJECT = "com.docker.compose.project"
SERVICE = "com.docker.compose.service"
DATA_PORTS = {"5432/tcp", "6379/tcp", "6380/tcp", "3306/tcp", "27017/tcp", "11211/tcp"}
ID = re.compile(r"[0-9a-f]{64}")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
DATA = re.compile(r"(?:^|[^a-z0-9])(?:db|database|postgres\w*|redis\w*|valkey\w*|keydb|mysql|mariadb|mongo\w*|memcached|timescaledb\w*|postgis)(?:$|[^a-z0-9])", re.I)


class UnverifiedTrial(Exception):
    pass


async def lock_run(session, tenant_id, run_id):
    """Serialize restart with importer lifecycle claims until commit."""
    where = (ImportRun.tenant_id == tenant_id, ImportRun.id == run_id)
    if session.get_bind().dialect.name == "sqlite":
        # SQLite ignores FOR UPDATE; acquire its write lock before reading state.
        await session.execute(update(ImportRun).where(*where).values(updated_at=ImportRun.updated_at))
    return await session.scalar(select(ImportRun).where(*where).with_for_update()
                                .execution_options(populate_existing=True))


def _only_config_binds(spec: dict[str, Any]) -> bool:
    # The isolated trial builder already restricts binds to copied, read-only config files.
    return all(
        (m.get("type") == "bind" and m.get("read_only") is True)
        if isinstance(m, dict) else (m.startswith("/") and m.endswith(":ro"))
        for m in spec.get("volumes", [])
    )


def label_stage(text, run, plan):
    doc = yaml.safe_load(text)
    labels = {RUN: run.id, TENANT: run.tenant_id}
    doc["networks"][TRIAL_NETWORK]["labels"] = labels
    candidates = []
    for service, spec in doc["services"].items():
        spec["labels"] = labels
        if (service not in plan.postgres_services and _only_config_binds(spec)
                and not DATA.search(f"{service} {spec.get('image', '')} {plan.locally_built.get(service, '')}")):
            candidates.append(service)
    return yaml.safe_dump(doc, sort_keys=False), candidates


def has_attestation(run):
    return run.state == IMPORT_STAGED and isinstance(run.summary, dict) and KEY in run.summary


def _require(condition):
    if not condition:
        raise UnverifiedTrial


async def _docker(engine, *args, **kwargs):
    try:
        return await asyncio.wait_for(engine._docker(*args, **kwargs), timeout=20)
    except (DockerEngineError, OSError, TimeoutError):
        raise UnverifiedTrial from None


def _project(run):
    project = f"{run.project}-staging"
    _require(re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project))
    return project


def _labels(run, project, **extra):
    return {PROJECT: project, RUN: run.id, TENANT: run.tenant_id, **extra}


async def _network(engine, lookup, run, project):
    (net,) = json.loads(await _docker(engine, "network", "inspect", "--", lookup))
    name = f"{project}_{TRIAL_NETWORK}"
    labels = _labels(run, project, **{"com.docker.compose.network": TRIAL_NETWORK})
    _require(net["Name"] == name and ID.fullmatch(net["Id"]) and lookup in (name, net["Id"])
             and net["Driver"] == "bridge" and net["Scope"] == "local" and net["Internal"] is True
             and net["EnableIPv6"] is False
             and net["Options"]["com.docker.network.bridge.gateway_mode_ipv4"] == "isolated"
             and all(net["Labels"].get(k) == v for k, v in labels.items()))
    return net


async def _check(engine, run, project, net, containers, candidates):
    _require(isinstance(containers, dict) and containers and isinstance(candidates, list)
             and all(NAME.fullmatch(svc) and ID.fullmatch(cid) for svc, cid in containers.items())
             and len(set(containers.values())) == len(containers) and set(candidates) <= containers.keys())
    members = set(net["Containers"] or {})
    _require(members <= set(containers.values()))
    inspected = json.loads(await _docker(engine, "container", "inspect", "--", *containers.values()))
    by_id = {item["Id"]: item for item in inspected}
    _require(len(inspected) == len(containers) and by_id.keys() == set(containers.values()))
    states, restartable = {}, {}
    for service, cid in containers.items():
        item = by_id[cid]
        config = item["Config"]
        labels = _labels(run, project, **{SERVICE: service, "com.docker.compose.oneoff": "False"})
        _require(all(config["Labels"].get(k) == v for k, v in labels.items()))
        host, settings = item["HostConfig"], item["NetworkSettings"]
        name = net["Name"]
        _require(host["NetworkMode"] in (name, net["Id"]) and host["Privileged"] is False
                 and host["PublishAllPorts"] is False and not host["PortBindings"]
                 and not any((settings["Ports"] or {}).values()) and set(settings["Networks"]) == {name})
        state = item["State"]
        running = (state["Status"] == "running" and state["Running"] is True
                   and state["Paused"] is False and state["Restarting"] is False)
        attached = settings["Networks"][name]["NetworkID"]
        _require((attached == net["Id"] and cid in members) if state["Running"] is True
                 else (attached in ("", net["Id"]) and cid not in members))
        states[service] = "Running" if running else {
            "exited": "Stopped", "paused": "Paused", "restarting": "Restarting", "dead": "Stopped",
            "created": "Not started",
        }.get(state["Status"], "Status unavailable")
        mounts = item["Mounts"]
        if (running and service in candidates and isinstance(mounts, list)
                and all(m["Type"] == "bind" and m["RW"] is False for m in mounts)
                and not config.get("Volumes") and not DATA_PORTS.intersection(config.get("ExposedPorts") or {})
                and not DATA.search(f"{service} {config['Image']}")):
            restartable[service] = cid
    return states, restartable


_INVALID = (UnverifiedTrial, KeyError, TypeError, ValueError, AttributeError)


async def attest(engine, run, args, yaml_text, services, candidates):
    """Only invoked after successful private stage. API requests never rediscover IDs."""
    try:
        project = _project(run)
        containers = {}
        for service in services:
            _require(NAME.fullmatch(service))
            cid = (await _docker(engine, *args, "ps", "--all", "--quiet", "--no-trunc", "--", service,
                                 stdin=yaml_text)).strip()
            _require(ID.fullmatch(cid))
            containers[service] = cid
        net = await _network(engine, f"{project}_{TRIAL_NETWORK}", run, project)
        states, restartable = await _check(engine, run, project, net, containers, candidates)
        _require(all(state == "Running" for state in states.values()))
        return {"network": net["Id"], "containers": containers, "restartable": list(restartable)}
    except _INVALID:
        raise UnverifiedTrial from None


async def current_trial(engine, run):
    try:
        _require(has_attestation(run))
        evidence = run.summary[KEY]
        project = _project(run)
        _require(ID.fullmatch(evidence["network"]))
        net = await _network(engine, evidence["network"], run, project)
        return await _check(engine, run, project, net, evidence["containers"], evidence["restartable"])
    except _INVALID:
        raise UnverifiedTrial from None


async def restart_trial(engine, run, service):
    _, restartable = await current_trial(engine, run)
    cid = restartable.get(service)
    _require(cid is not None)
    result = await _docker(engine, "container", "restart", "--", cid)
    _require(result.strip() == cid)
