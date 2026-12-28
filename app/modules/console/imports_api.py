"""Tenant-scoped import projection and isolated trial controls for the Console."""

import re
from collections import defaultdict, deque
from io import StringIO

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_api_admin, require_plugin, require_team_manager
from app.config import get_settings
from app.db import DB_SESSION
from app.models import AdminUser, AuditEvent, ImportRun
from app.models.import_run import (
    IMPORT_CUTTING_OVER,
    IMPORT_FAILED,
    IMPORT_FINALIZED,
    IMPORT_FINALIZING,
    IMPORT_LIVE,
    IMPORT_PLANNED,
    IMPORT_ROLLED_BACK,
    IMPORT_ROLLING_BACK,
    IMPORT_STAGED,
    IMPORT_STAGING,
)
from app.models.team import TEAM_MANAGERS
from app.modules.importers import trial_controls
from app.modules.importers.service import _now
from app.services.docker_engine import DockerEngine
from app.services.plugin_state import PluginStateService

router = APIRouter(prefix="/api/v1/console/imports", tags=["api"])

# Compose identifiers only; do not project underlying volume names, paths or metadata.
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
_STATUS = {
    IMPORT_PLANNED: "Import planned.",
    IMPORT_STAGING: "Creating the trial copy.",
    IMPORT_STAGED: "Trial copy verified.",
    IMPORT_CUTTING_OVER: "Cutover in progress.",
    IMPORT_LIVE: "Import is live.",
    IMPORT_ROLLING_BACK: "Rollback in progress.",
    IMPORT_ROLLED_BACK: "Rolled back to the source.",
    IMPORT_FAILED: "Import failed.",
    IMPORT_FINALIZING: "Finalization in progress.",
    IMPORT_FINALIZED: "Import finalized.",
}


_TRIAL_ENDPOINT = re.compile(r"([A-Za-z0-9][A-Za-z0-9_.-]*):([1-9][0-9]{0,4})")
_HTTP_ANSWER = re.compile(r"http:[1-5][0-9]{2}")
_EVENT_LINE = re.compile(r"\[([0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2})\] (.*)")
# Match only known importer messages. Arguments (including exception text) are never emitted.
_EVENTS = (
    (r"planned by .+", "Import planned."),
    (r"stage requested by .+", "Trial requested."),
    (r"cutover requested by .+", "Cutover requested."),
    (r"rollback requested by .+", "Rollback requested."),
    (r"finalize requested by .+", "Finalization requested."),
    (r"isolated trial endpoints responded: .+", "Isolated trial endpoints responded."),
    (r"trial copy matches live on ports \+[0-9]+: .+", "Trial probes matched source probes."),
    (r"LIVE on the engine: .+", "Cutover completed."),
    (r"Coolify containers are serving again", "Source service restored."),
    (r"rolled back; .+ is stopped, Coolify serves", "Rollback completed."),
    (r"Trial service restarted: .+", "Trial service restarted."),
    (r"removed the trial copy", "Trial copy removed."),
    (r"could not remove the trial copy: .+", "Trial cleanup failed."),
    (r"FINALIZED: served by the engine; rollback is no longer possible", "Import finalized."),
    (r"FAILED: .*", "Import failed."),
)


class ImportOut(BaseModel):
    id: str
    project: str
    state: str
    services: list[str]
    volumes: list[str]
    actions: list[str]


class ImportDetailOut(ImportOut):
    service_states: dict[str, str]
    controls: dict[str, list[str]] | None = None
    log: str


def _names(values: object, *, key: str | None = None) -> list[str]:
    if not isinstance(values, list):
        return []
    if key is not None:
        values = [value.get(key) for value in values if isinstance(value, dict)]
    return [value for value in values if isinstance(value, str) and _NAME.fullmatch(value)]


def _summary(run: ImportRun) -> dict:
    return run.summary if isinstance(run.summary, dict) else {}


def _project(run: ImportRun) -> ImportOut:
    summary = _summary(run)
    return ImportOut(
        id=run.id,
        project=run.project,
        state=run.state if run.state in _STATUS else "unknown",
        services=_names(summary.get("services")),
        volumes=_names(summary.get("volumes"), key="key"),
        # No project-level controls; importer rollback affects live traffic.
        actions=[],
    )


def _service_states(summary: dict, services: list[str]) -> dict[str, str]:
    states = dict.fromkeys(services, "Status unavailable")
    probes = summary.get("stage_probe")
    if not isinstance(probes, dict):
        return states

    # Older runs store answers by original host port; isolated trials use service:port.
    # Do not attribute an answer if the host port maps to multiple services.
    port_services: dict[str, set[str]] = defaultdict(set)
    ports = summary.get("ports")
    if isinstance(ports, list):
        for entry in ports:
            if isinstance(entry, dict):
                port, service = entry.get("host_port"), entry.get("service")
                if type(port) is int and 1 <= port <= 65535 and isinstance(service, str):
                    port_services[str(port)].add(service)

    excluded = set(_names(summary.get("stage_exclude")))
    answers: dict[str, set[bool]] = defaultdict(set)
    for endpoint, answer in probes.items():
        if not isinstance(endpoint, str) or not isinstance(answer, str):
            continue
        trial = _TRIAL_ENDPOINT.fullmatch(endpoint)
        if trial and int(trial[2]) <= 65535:
            service = trial[1]
        elif len(port_services.get(endpoint, ())) == 1:
            service = next(iter(port_services[endpoint]))
        else:
            continue
        if service not in states or service in excluded:
            continue
        if answer == "closed":
            answers[service].add(False)
        elif answer == "tcp" or _HTTP_ANSWER.fullmatch(answer):
            answers[service].add(True)

    for service, observed in answers.items():
        if len(observed) > 1:
            outcome = "mixed responses"
        else:
            outcome = "responded" if True in observed else "no response"
        states[service] = f"Historical stage probe: {outcome}"
    return states


def _event_history(run: ImportRun) -> str:
    history: deque[str] = deque(maxlen=100)
    for line in StringIO(run.log or ""):
        event = _EVENT_LINE.fullmatch(line.rstrip("\n"))
        if event is None:
            continue
        timestamp, message = event.groups()
        for pattern, label in _EVENTS:
            if re.fullmatch(pattern, message):
                history.append(f"[{timestamp} UTC] {label}")
                break
    return "\n".join(history) if history else _STATUS.get(run.state, "Status unavailable.")


def _tenant_runs(admin: AdminUser):
    return select(ImportRun).where(ImportRun.tenant_id == admin.tenant_id)


@router.get("")
async def list_imports(
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> list[ImportOut]:
    runs = await session.scalars(_tenant_runs(admin).order_by(ImportRun.created_at.desc()))
    return [_project(run) for run in runs]


@router.get("/{run_id}", response_model_exclude_none=True)
async def get_import(
    run_id: str,
    response: Response,
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(get_current_api_admin),
) -> ImportDetailOut:
    run = await session.scalar(_tenant_runs(admin).where(ImportRun.id == run_id))
    if run is None:
        raise HTTPException(status_code=404, detail="Import run not found.")
    response.headers["Cache-Control"] = "no-store"
    projected = _project(run)
    states = _service_states(_summary(run), projected.services)
    controls = None
    settings = get_settings()
    if trial_controls.has_attestation(run) and await PluginStateService(session, settings).is_on(
        "importers", admin.tenant_id
    ):
        try:
            live, restartable = await trial_controls.current_trial(DockerEngine(), run)
        except trial_controls.UnverifiedTrial:
            pass  # Historical observations are explicitly labeled as such.
        else:
            states.update({service: live[service] for service in projected.services if service in live})
            if settings.enable_provider_actions and admin.role in TEAM_MANAGERS:
                controls = {service: ["restart"] for service in projected.services if service in restartable} or None
    return ImportDetailOut(
        **projected.model_dump(),
        service_states=states,
        controls=controls,
        log=_event_history(run),
    )


@router.post("/{run_id}/services/{service}/restart", status_code=204,
             dependencies=[Depends(require_plugin("importers"))])
async def restart_service(
    run_id: str,
    service: str,
    session: AsyncSession = DB_SESSION,
    admin: AdminUser = Depends(require_team_manager),
) -> Response:
    if not get_settings().enable_provider_actions:
        raise HTTPException(status_code=403, detail="Provider actions are disabled.")
    run = await trial_controls.lock_run(session, admin.tenant_id, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Import run not found.")
    if not trial_controls.has_attestation(run) or service not in _project(run).services:
        raise HTTPException(status_code=409, detail="Trial service restart is unavailable.")
    actor = admin.email
    try:
        await trial_controls.restart_trial(DockerEngine(), run, service)
    except trial_controls.UnverifiedTrial:
        session.add(AuditEvent(actor_email=actor, action="import.service.restart.unverified",
                               target=run.project, details=f"{run.id}/{service}"))
        await session.commit()
        raise HTTPException(status_code=409, detail="Trial service restart could not be verified.") from None
    session.add(AuditEvent(actor_email=actor, action="import.service.restart",
                           target=run.project, details=f"{run.id}/{service}"))
    run.log = (run.log or "") + f"[{_now()}] Trial service restarted: {service}\n"
    await session.commit()
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
