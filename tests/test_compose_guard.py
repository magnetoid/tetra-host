import re
import time

import pytest
import yaml

from app.services.app_catalog import load_catalog, normalize_compose_for_engine, refused_templates
from app.services.compose_guard import why_refused


def compose(service: dict | None = None, **top) -> str:
    return yaml.safe_dump({"services": {"app": {"image": "nginx", **(service or {})}}, **top})


@pytest.mark.parametrize(
    "service",
    [
        {},
        {"volumes": ["data:/data", "/etc/localtime:/etc/localtime:ro"]},
        {"volumes": [{"type": "tmpfs", "target": "/tmp"}, "/var/cache"]},
        {"cap_drop": ["ALL"], "cap_add": ["CHOWN", "CAP_SYS_NICE"]},
        {"security_opt": ["no-new-privileges:true"], "read_only": True},
        {"volumes": [{"type": "volume", "source": "data", "target": "/x"}]},
        {
            "volumes": [
                {"type": "bind", "source": "/etc/localtime", "target": "/etc/localtime", "read_only": True}
            ]
        },
        {"logging": {"driver": "json-file", "options": {"max-size": "10m", "max-file": "3"}}},
        {"deploy": {"replicas": 1, "resources": {"limits": {"cpus": "1", "memory": "1g"}}}},
        {"user": "${PUID:-1000}:1000"},
        {"privileged": False},
        {
            "image": "nginx:${TAG:-1}", "environment": {"A": "${A:-1}"}, "ports": ["${P:-22}:22"],
            "mem_limit": "${M:-1g}",
        },
        {"labels": {"price": "5$$"}},
    ],
)
def test_an_ordinary_app_may_run(service):
    assert why_refused(compose(service)) is None


@pytest.mark.parametrize("service", [{"network_mode": "service:db"}, {"volumes_from": ["db:ro"]}])
def test_a_service_may_lean_on_another_of_the_same_app(service):
    services = {"app": {"image": "nginx", **service}, "db": {"image": "postgres"}}
    assert why_refused(yaml.safe_dump({"services": services})) is None


@pytest.mark.parametrize(
    ("service", "says"),
    [
        ({"volumes": ["/var/run/docker.sock:/var/run/docker.sock:ro"]}, "Docker"),
        ({"volumes": [{"type": "bind", "source": "/run/docker.sock", "target": "/s"}]}, "Docker"),
        ({"volumes": ["/tmp:/tmp"]}, "folder of the server"),
        ({"volumes": ["/etc/localtime/../../root:/x:ro"]}, "folder of the server"),
        ({"volumes": ["~/x:/x"]}, "folder of the server"),
        ({"volumes": ["./../../x:/x"]}, "folder of the server"),
        ({"volumes": ["./data:/x"]}, "folder of the server"),
        ({"volumes": [".:/x"]}, "folder of the server"),
        ({"volumes": [{"type": "bind", "source": "./a", "target": "/a", "content": "x"}]}, "file"),
        ({"volumes": ["${DATA:-/data}:/x"]}, "folder of the server"),
        ({"volumes": ["${DATA}:/x"]}, "folder of the server"),
        ({"volumes": [{"type": "bind", "source": "${DATA:-/data}", "target": "/x"}]}, "folder of the server"),
        ({"volumes": [{"source": "/data", "target": "/x"}]}, "folder of the server"),
        ({"privileged": True}, "full access"),
        ({"privileged": "${P:-true}"}, "full access"),
        ({"cap_add": ["SYS_ADMIN"]}, "SYS_ADMIN"),
        ({"cap_add": ["cap_sys_module"]}, "SYS_MODULE"),
        ({"cap_add": ["ALL"]}, "ALL"),
        ({"security_opt": ["seccomp=unconfined"]}, "protection"),
        ({"security_opt": ["label:disable"]}, "protection"),
        ({"devices": ["/dev/sda:/dev/sda"]}, "devices"),
        ({"network_mode": "host"}, "network"),
        ({"network_mode": "container:other"}, "network"),
        ({"pid": "host"}, "pid"),
        ({"volumes_from": ["container:other"]}, "volumes_from"),
        ({"labels": {"tetra": "http://bank.example"}}, "address"),
        ({"labels": ["tetra.reverse_proxy=evil:80"]}, "address"),
        ({"labels": ["tetra_1=http://bank.example"]}, "address"),
        # Compose fills these in after the check.
        ({"labels": ["${X:-tetra}=http://bank.example"]}, "variable"),
        ({"labels": {"$X": "http://bank.example"}}, "variable"),
        ({"volumes_from": ["${X:-container:other-db-1}"]}, "another app"),
        ({"network_mode": "service:${X:-db}"}, "network"),
        ({"volumes": [{"type": "${T:-bind}", "source": "data", "target": "/x"}]}, "folder of the server"),
        # Without a dot it is a folder too, when the type says so.
        ({"volumes": [{"type": "bind", "source": "data", "target": "/x"}]}, "folder of the server"),
        ({"volumes": ["da/ta:/x"]}, "folder of the server"),
        ({"volumes": [{"type": "npipe", "source": "data", "target": "/x"}]}, "folder of the server"),
        # One letter is a drive of Windows to Compose, and what follows is a folder.
        ({"volumes": ["a:../../../etc:/x"]}, "folder of the server"),
        ({"volumes_from": ["other-db-1"]}, "another app"),
        ({"network_mode": "service:other"}, "network"),
        # The router's reader leaves out the space.
        ({"labels": [" tetra_1=http://bank.example"]}, "address"),
        ({"labels": {" tetra_1": "http://bank.example"}}, "address"),
        # The server's own daemon makes these connections and reads these files.
        ({"logging": {"driver": "syslog", "options": {"syslog-address": "tcp://127.0.0.1:1"}}}, "log"),
        ({"logging": {"driver": "json-file", "options": {"tls-key": "/etc/shadow"}}}, "log"),
        ({"logging": "syslog"}, "log"),
        ({"deploy": {"resources": {"reservations": {"devices": [{"driver": "cdi"}]}}}}, "devices"),
        ({"deploy": 5}, "deploy"),
        # The container could change the server's own.
        ({"volumes": ["/etc/localtime:/x"]}, "folder of the server"),
        ({"volumes": [{"type": "bind", "source": "/etc/timezone", "target": "/x"}]}, "folder of the server"),
        ({"volumes": [{"target": "/x", "elsewhere": "/"}]}, "elsewhere"),
        # What isn't known is refused, so a new option of Compose can't open the server by itself.
        ({"something_new": 1}, "something_new"),
    ],
)
def test_an_app_that_could_reach_the_server_is_refused(service, says):
    assert says in (why_refused(compose(service)) or "")


@pytest.mark.parametrize(
    "top",
    [
        {"networks": {"edge": {"external": True}}},
        {"networks": {"x": {"name": "tetra-edge"}}},
        {"volumes": {"data": {"external": True}}},
        {"volumes": {"data": {"name": "other_data"}}},
        {"volumes": {"data": {"driver_opts": {"type": "none", "o": "bind", "device": "/"}}}},
        {"secrets": {"s": {"file": "/etc/shadow"}}},
        {"include": ["/x.yml"]},
        {"volumes": {"${X:-data}": {}}},
        {"networks": {"x_default": {}}},
    ],
)
def test_nothing_of_others_is_joined(top):
    assert why_refused(compose(**top))


@pytest.mark.parametrize("text", ["", "[]", "services: []", "services: {app: 1}", "a: [", "services: {}"])
def test_what_cannot_be_read_is_refused(text):
    assert why_refused(text)


# Those that need the server itself. Adding a template that lands here needs a decision.
NEEDS_THE_SERVER = {
    "anythingllm", "apprise-api", "appwrite", "authentik", "autobase", "beszel", "beszel-agent",
    "changedetection", "cloudflare-ddns", "cloudflared", "deno-kv", "diun", "dozzle",
    "dozzle-with-auth", "esphome", "forgejo-with-runner", "forgejo-with-runner-with-mariadb",
    "forgejo-with-runner-with-mysql", "forgejo-with-runner-with-postgresql", "foundryvtt",
    "gitea-runner", "github-runner", "glances", "homarr", "home-assistant", "jenkins",
    "jupyter-notebook-python", "kuzzle", "netbird-client", "obsidian", "pi-hole", "portainer",
    "spacebot", "tailscale-client", "trigger", "wings", "wireguard-easy",
}  # fmt: skip
# Compose refuses these already: they bring files in a way that only Coolify knows.
BRINGS_A_FILE = {
    "appflowy", "chaskiq", "chibisafe", "docker-registry", "filebrowser", "firefly", "garage",
    "glance", "homepage", "invoice-ninja", "librechat", "litellm", "mailpit", "mixpost",
    "obsidian-livesync", "openpanel", "opnform", "pterodactyl-panel", "pterodactyl-with-wings",
    "rybbit", "searxng", "seaweedfs", "signoz", "soju", "supabase", "superset-with-postgresql",
    "swetrix", "traccar",
}  # fmt: skip


def test_the_catalog_has_no_other_templates_that_need_the_server():
    assert set(refused_templates()) == NEEDS_THE_SERVER | BRINGS_A_FILE


def test_every_volume_of_an_offered_template_has_a_name_that_compose_takes():
    for template in load_catalog():
        if template.slug not in refused_templates():
            volumes = yaml.safe_load(normalize_compose_for_engine(template.decoded_compose())).get("volumes")
            assert all(re.fullmatch(r"[a-zA-Z0-9._-]+", name) for name in volumes or {}), template.slug


@pytest.mark.parametrize(
    "option",
    [
        # Compose reads these as "type: bind, source: /" and as a label of the router.
        'volumes: [{target: /x, !!binary "dHlwZQ==": bind, !!binary "c291cmNl": /}]',
        'labels: [!!binary "dGV0cmFfMT1odHRwOi8vYmFuay5leGFtcGxl"]',
        "labels: 5",
        "volumes: 5",
        "user: 2001-99-99",
        'user: !!int "abc"',
        "command: &a {x: [*a]}",
        "command: " + "[" * 100 + "]" * 100,
        "command: " + "[" * 500 + "]" * 500,
        "command: " + "[" * 3000 + "]" * 3000,
    ],
)
def test_odd_text_is_refused_and_not_an_error(option):
    text = f"services:\n  app:\n    image: nginx\n    {option}\n"
    assert why_refused(text)
    assert why_refused(normalize_compose_for_engine(text))


def test_a_small_file_that_grows_is_refused_at_once():
    lines = ["x-0: &a0 [1, 1, 1, 1, 1, 1, 1, 1, 1]"]
    lines += [f"x-{n}: &a{n} [{', '.join([f'*a{n - 1}'] * 9)}]" for n in range(1, 12)]
    text = "\n".join([*lines, "services: {app: {image: nginx, command: *a11}}"])
    began = time.monotonic()
    assert why_refused(text) and why_refused(normalize_compose_for_engine(text))
    assert time.monotonic() - began < 2


def test_a_service_called_container_opens_no_other_app():
    services = {"app": {"image": "nginx", "volumes_from": ["container:ro"]}, "container": {"image": "nginx"}}
    assert why_refused(yaml.safe_dump({"services": services}))
