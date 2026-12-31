"""What the check lets through, as Compose itself reads it. Nothing is started."""

import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.services.app_catalog import (
    load_catalog,
    normalize_compose_for_engine,
    refused_templates,
    render_service_vars,
)
from app.services.child_env import child_env
from app.services.compose_guard import _HARMLESS_FILES

# Offered, and still Compose refuses them. The list may only get shorter.
ASKS_FOR_A_SETTING = {
    "bugsink", "bulwark", "cap", "celld", "convex", "docmost", "electricsql", "ente-photos", "grist",
    "healthchecks", "matrix-synapse-with-postgresql", "matrix-synapse-with-sqlite", "newt-pangolin",
    "palworld", "peertube", "pgadmin", "plunk", "rallly", "satisfactory", "typesense", "usesend", "zero",
}  # fmt: skip
WRITTEN_FOR_ANOTHER_PANEL = {
    "affine", "buzz", "drupal-with-postgresql", "elasticsearch-with-kibana", "ente-photos-with-s3",
    "executor", "formbricks", "hatchet", "hoppscotch", "langfuse", "penpot-with-s3", "pgbackweb",
}  # fmt: skip


def _compose(*args: str, text: str = "") -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", "compose", *args], input=text, capture_output=True, text=True, timeout=60, check=False,
        env=child_env(render_service_vars(text, domain="app.example.com")),
    )


if shutil.which("docker") is None or _compose("version").returncode:
    pytest.skip("needs Docker Compose", allow_module_level=True)


def outside(text: str) -> list[str] | None:
    """What an app would reach outside itself, or None when Compose refuses the file."""
    answer = _compose("-p", "check", "-f", "-", "--env-file", "/dev/null", "config", "--format", "json", text=text)
    if answer.returncode:
        return None
    found = []
    for service in json.loads(answer.stdout)["services"].values():
        for mount in service.get("volumes") or []:
            harmless = mount.get("source") in _HARMLESS_FILES and mount.get("read_only")
            if mount["type"] not in ("volume", "tmpfs") and not harmless:
                found.append(mount["source"])
        found += [name for name in service.get("volumes_from") or [] if name.startswith("container:")]
        found += [label for label in service.get("labels") or {} if label.lower().startswith("tetra")]
        if (driver := (service.get("logging") or {}).get("driver")) not in (None, "json-file", "local", "none"):
            found.append(driver)
        if "devices" in json.dumps(service.get("deploy") or {}):
            found.append("devices")
    return found


@pytest.mark.parametrize(
    "option",
    [
        "volumes: [{type: bind, source: data, target: /x}]",
        'volumes: ["a:../../../etc:/x"]',
        'volumes_from: ["${X:-container:other-db-1}"]',
        'labels: ["${X:-tetra}=http://bank.example"]',
        'volumes: [{target: /x, !!binary "dHlwZQ==": bind, !!binary "c291cmNl": /}]',
        'volumes: ["/etc/localtime:/x"]',
        "logging: {driver: syslog}",
    ],
)
def test_compose_shows_what_is_outside(option):
    """So that the test below isn't blind."""
    assert outside(f"services:\n  app:\n    image: nginx\n    {option}\n")


def test_no_offered_template_reaches_outside():
    offered = {
        t.slug: normalize_compose_for_engine(t.decoded_compose())
        for t in load_catalog() if t.slug not in refused_templates()
    }
    with ThreadPoolExecutor(8) as pool:
        found = dict(zip(offered, pool.map(outside, offered.values()), strict=True))
    assert {slug: what for slug, what in found.items() if what} == {}
    unread = {slug for slug, what in found.items() if what is None}
    assert unread <= ASKS_FOR_A_SETTING | WRITTEN_FOR_ANOTHER_PANEL
