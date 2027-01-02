"""Edge service — publishes Tetra-managed app containers through Caddy.

caddy-docker-proxy watches the Docker socket and turns container **labels** into routes, so to
expose an installed app we attach Caddy labels to its public service. Caddy joins the app's own
network (``DockerEngine.deploy_public_stack``): on one that all apps share, each could reach the
apps of other teams. TLS for ``*.<apps_base_domain>`` is
terminated upstream by nginx (this box's public edge); Caddy routes by Host header to the app.

This is **opt-in**: only active when ``edge_network`` + ``apps_base_domain`` are configured, so
deploying the code with the infra absent is a safe no-op (apps deploy exactly as before).
"""

import logging
from typing import Any

import yaml

from app.config import get_settings
from app.services.docker_engine import sanitize_project_name

logger = logging.getLogger(__name__)

# The router writes down each request it answers, and Analytics counts from that. What follows ? can
# hold names and keys, so it is cut off first. The router itself leaves out cookies and passwords.
LOG_LABELS = {
    "tetra.log.format": "filter",
    "tetra.log.format.wrap": "json",
    "tetra.log.format.fields.request>uri": "regexp [?].* ?",
    "tetra.log.format.fields.request>headers>Referer": "regexp [?].* ?",
}


def without_request_log(compose_yaml: str) -> str:
    """The same stack, of which the router writes nothing down."""
    doc = yaml.safe_load(compose_yaml)
    for service in doc["services"].values():
        if isinstance(service, dict) and "labels" in service:
            labels = _labels_to_dict(service["labels"])
            service["labels"] = {k: v for k, v in labels.items() if k not in LOG_LABELS}
    return yaml.safe_dump(doc, sort_keys=False, default_flow_style=False)


def edge_enabled() -> bool:
    settings = get_settings()
    return bool(settings.edge_network and settings.apps_base_domain)


def app_hostname(project: str) -> str:
    return f"{project}.{get_settings().apps_base_domain}"


def _labels_to_dict(labels: Any) -> dict[str, str]:
    """Compose labels may be a list ('k=v'/'k') or a map; normalize to a map."""
    if isinstance(labels, dict):
        return {str(k): "" if v is None else str(v) for k, v in labels.items()}
    result: dict[str, str] = {}
    if isinstance(labels, list):
        for item in labels:
            text = str(item)
            key, _, value = text.partition("=")
            result[key.strip()] = value.strip()
    return result


def _join_default(svc: dict[str, Any]) -> None:
    """The network of the app where the router is. A service that names none is on it already."""
    networks = svc.get("networks")
    if isinstance(networks, dict) and networks:
        networks.setdefault("default", {})
    elif isinstance(networks, list) and networks and "default" not in networks:
        svc["networks"] = [*networks, "default"]


def _public_service(services: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    """Pick the web-facing service: the one whose env references SERVICE_FQDN_* (the
    catalog's marker for the public service), else the first service."""
    for name, svc in services.items():
        if not isinstance(svc, dict):
            continue
        env = svc.get("environment") or []
        env_text = " ".join(env) if isinstance(env, list) else " ".join(f"{k}={v}" for k, v in env.items()) if isinstance(env, dict) else ""
        if "SERVICE_FQDN_" in env_text:
            return name, svc
    for name, svc in services.items():
        if isinstance(svc, dict):
            return name, svc
    return None


def public_service(compose_yaml: str) -> str:
    """The name of the part of a stack that answers visitors."""
    doc = yaml.safe_load(compose_yaml)
    chosen = _public_service((doc.get("services") or {}) if isinstance(doc, dict) else {})
    return chosen[0] if chosen else ""


def apply_edge(compose_yaml: str, *, project: str, port: str) -> str:
    """Attach Caddy routing labels to a compose stack's public service. No-op (returns
    input unchanged) when the edge is not configured.

    Only the address from the panel goes here. The app's own domains have a route beside the app
    (``app/modules/domains/routes_stack.py``): an address must never be in two places."""
    if not edge_enabled():
        return compose_yaml
    try:
        doc = yaml.safe_load(compose_yaml)
    except yaml.YAMLError:
        logger.warning("edge routing skipped for project %s: compose YAML failed to parse", project)
        return compose_yaml
    if not isinstance(doc, dict):
        return compose_yaml

    services = doc.get("services") or {}
    chosen = _public_service(services)
    if not chosen:
        return compose_yaml
    name, svc = chosen

    host = app_hostname(project)
    # The name Compose gives the container. It stays when a new version replaces the old one.
    container = svc.get("container_name") or f"{sanitize_project_name(project)}-{name}-1"

    labels = _labels_to_dict(svc.get("labels"))
    # We run caddy-docker-proxy with a CUSTOM label prefix ("tetra") so it ONLY ever reads
    # our labels — never the `caddy.*` labels other tenants' containers carry on this shared
    # box. http:// => Caddy serves HTTP-only (no ACME); nginx terminates the wildcard TLS.
    labels["tetra"] = f"http://{host}"
    labels["tetra.reverse_proxy"] = f"{container}:{port or 80}"
    labels.update(LOG_LABELS)
    svc["labels"] = labels

    logger.info("edge route attached for project %s: %s", project, host)
    _join_default(svc)
    return yaml.safe_dump(doc, sort_keys=False, default_flow_style=False)
