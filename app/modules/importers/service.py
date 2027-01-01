"""Coolify → Tetra Engine importer: plan, trial copy, cutover, rollback.

Flow for one Coolify compose application (roadmap phase 4):

1. **plan**: read the app's rendered compose + ``.env`` from Coolify's data dir, rewrite
   them (``compose.build_stack``), check images and volumes exist, record a run. Read-only.
2. **stage**: a trial copy next to the live app — project ``<project>-staging``, host
   ports shifted by ``STAGE_PORT_OFFSET``, background workers excluded, volumes copied
   hot except PostgreSQL, which requires a detached verified restore. Passes when every
   port answers like the live one does.
3. **cutover**: stop the Coolify containers (``docker compose stop``, so they stay on
   disk), copy volumes cold, start ``<project>`` on the original ports. nginx already
   proxies those ports, so no proxy change is needed. Passes when every port answers as
   it did before the stop; otherwise the Coolify containers are started again.
4. **rollback** (during the soak): stop ``<project>``, start the Coolify containers.
   Writes made on the engine after cutover are not copied back.

Apps that Coolify serves only through its Traefik proxy (no host port) are **routed**:
the plan gives each routed service a free loopback port, the live answer is read through
Traefik with the app's Host header, and the engine copy is compared on its own port with
the same header. After cutover the box's nginx must be pointed at that port; the panel
cannot write ``/etc/nginx`` (``ProtectSystem=full``), so the run records the exact change
(``summary.routes``) and it is applied as an ops step until the engine edge does it.

Coolify's own start/stop API is deliberately not used: stopping through Coolify removes
the containers, which would turn a seconds-long rollback into a rebuild.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.session import _REPO_ROOT, session_scope
from app.models.audit import AuditEvent
from app.models.deployment import BUILDER_IMPORT, STATUS_READY, Deployment
from app.models.import_run import (
    IMPORT_BUSY_STATES,
    IMPORT_CUTTING_OVER,
    IMPORT_ENDED,
    IMPORT_FAILED,
    IMPORT_FINALIZED,
    IMPORT_FINALIZING,
    IMPORT_LIVE,
    IMPORT_PLANNED,
    IMPORT_ROLLED_BACK,
    IMPORT_ROLLING_BACK,
    IMPORT_STAGED,
    IMPORT_STAGING,
    ImportRun,
)
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP, TenantResource
from app.modules.importers.compose import (
    ComposeImportError,
    ImportPlan,
    MissingRoutePort,
    build_stack,
    image_repository,
)
from app.modules.importers.host import HostOps, probe_port, probe_upstream
from app.services.deployment_history import forget_app
from app.services.docker_engine import DockerEngine, DockerEngineError, sanitize_project_name
from app.services.http import ProviderAPIError
from app.services.placement import OF_THE_PANEL, why_taken
from app.services.quota import QuotaService
from app.services.refusals import Refused
from app.services.secrets import decrypt, encrypt
from app.services.stack_names import (
    is_cleared_away,
    is_reserved,
    name_holder,
    stack_owner,
    taken,
    trial_stack,
)

logger = logging.getLogger(__name__)

STAGE_PORT_OFFSET = 10000
# Loopback ports handed to routed services (stage copies use these + STAGE_PORT_OFFSET).
ROUTE_PORT_RANGE = range(9200, 9900)
# How long Coolify's containers may take to serve again after a restart of the panel.
RECOVERY_SECONDS = 600
_UUID_RE = re.compile(r"^[a-z0-9]{6,64}$")

ACTION_STAGE = "stage"
ACTION_CUTOVER = "cutover"
ACTION_ROLLBACK = "rollback"
ACTION_FINALIZE = "finalize"
_ALLOWED_FROM = {
    ACTION_STAGE: {IMPORT_PLANNED, IMPORT_STAGED, IMPORT_FAILED, IMPORT_ROLLED_BACK},
    ACTION_CUTOVER: {IMPORT_STAGED, IMPORT_FAILED, IMPORT_ROLLED_BACK},
    # From failed: a rollback that didn't work left the site down.
    ACTION_ROLLBACK: {IMPORT_LIVE, IMPORT_FAILED},
    ACTION_FINALIZE: {IMPORT_LIVE},
}
_BUSY_STATE = {
    ACTION_STAGE: IMPORT_STAGING,
    ACTION_CUTOVER: IMPORT_CUTTING_OVER,
    ACTION_ROLLBACK: IMPORT_ROLLING_BACK,
    ACTION_FINALIZE: IMPORT_FINALIZING,
}

Probe = Callable[..., Awaitable[str]]  # (port, *, vhost=None) -> answer
UpstreamProbe = Callable[[str, str], Awaitable[str]]  # (proxy_url, vhost) -> answer
Sleep = Callable[[float], Awaitable[None]]
SessionFactory = Callable[[], Any]

# Background steps must outlive the request that started them (see deploys/running.py).
_background_tasks: set[asyncio.Task] = set()


def spawn_background(coro) -> None:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


class ImporterError(Refused):
    pass


def default_stacks_dir() -> str:
    configured = get_settings().engine_stacks_dir.strip()
    return configured or str(Path(_REPO_ROOT) / "data" / "stacks")


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")


def _imported_tag(project: str, service: str, source_ref: str) -> str:
    tag = source_ref.rsplit(":", 1)[-1] if ":" in source_ref.split("/")[-1] else "latest"
    name = re.sub(r"[^a-z0-9._-]+", "-", f"{project}-{service}".lower()).strip("-.")
    clean_tag = re.sub(r"[^A-Za-z0-9_.-]+", "", tag)[:12] or "latest"
    return f"{name}:imported-{clean_tag}"


def _image(run: ImportRun) -> str:
    """What the app's deployment says it was made from."""
    return f"coolify:{run.source_ref}"[:255]


def _brought_by(run: ImportRun) -> str:
    """In the log of the app's deployment. Another import of the same source has another id."""
    return f"(run {run.id})"


class CoolifyImporter:
    def __init__(
        self,
        *,
        engine: DockerEngine | None = None,
        coolify: Any = None,
        probe: Probe = probe_port,
        upstream_probe: UpstreamProbe = probe_upstream,
        sleep: Sleep = asyncio.sleep,
        session_factory: SessionFactory = session_scope,
        stacks_dir: str | None = None,
        wait_seconds: float = 180.0,
        poll_seconds: float = 3.0,
    ) -> None:
        settings = get_settings()
        self.settings = settings
        self.engine = engine or DockerEngine()
        self.host = HostOps(self.engine, helper_image=settings.import_helper_image)
        self.coolify = coolify
        self.probe = probe
        self.upstream_probe = upstream_probe
        self.sleep = sleep
        self.session_factory = session_factory
        self.stacks_dir = stacks_dir or default_stacks_dir()
        self.wait_seconds = wait_seconds
        self.poll_seconds = poll_seconds

    # ── queries ──────────────────────────────────────────────────────────────

    async def list_runs(self, session: AsyncSession, tenant_id: str) -> list[ImportRun]:
        rows = await session.scalars(
            select(ImportRun)
            .where(ImportRun.tenant_id == tenant_id)
            .order_by(ImportRun.created_at.desc())
        )
        return list(rows)

    async def get_run(self, session: AsyncSession, tenant_id: str, run_id: str) -> ImportRun:
        run = await session.get(ImportRun, run_id)
        if run is None or run.tenant_id != tenant_id:
            raise ImporterError("Import run not found.", 404)
        return run

    # ── plan ─────────────────────────────────────────────────────────────────

    def _source_dir(self, uuid: str) -> str:
        return f"{self.settings.coolify_data_dir.rstrip('/')}/applications/{uuid}"

    def _files_dir(self, project: str) -> str:
        return f"{self.stacks_dir.rstrip('/')}/{project}/files"

    def _build(
        self,
        run_like: dict[str, Any],
        compose_text: str,
        env_text: str,
        *,
        stage: bool,
        run_id: str = "",
    ) -> tuple[str, ImportPlan]:
        project = trial_stack(run_like["project"]) if stage else run_like["project"]
        return build_stack(
            compose_text,
            env_text,
            source_project=run_like["source_project"],
            source_dir=run_like["source_dir"],
            project=project,
            files_dir=self._files_dir(project),
            port_offset=STAGE_PORT_OFFSET if stage else 0,
            exclude=sorted(
                set(run_like.get("skip", []))
                | (set(run_like.get("stage_exclude", [])) if stage else set())
            ),
            image_ports=run_like.get("image_ports"),
            local_only_images=list(run_like.get("kong_images") or {}),
            image_overrides={**(run_like.get("image_overrides") or {}), **(run_like.get("kong_images") or {})},
            publish={r["service"]: int(r["host_port"]) for r in run_like.get("routes") or []},
            made_by=run_id,
        )

    async def plan(
        self,
        session: AsyncSession,
        *,
        tenant_id: str,
        actor: str,
        app_uuid: str,
        project: str,
        stage_exclude: list[str] | None = None,
    ) -> ImportRun:
        app_uuid = (app_uuid or "").strip().lower()
        if not _UUID_RE.match(app_uuid):
            raise ImporterError("That does not look like a Coolify application uuid.", 422)
        project = sanitize_project_name(project)
        if project == app_uuid:
            raise ImporterError("Choose a project name different from the Coolify uuid.", 422)
        await self._ensure_free(session, tenant_id, app_uuid, project)

        source_dir = self._source_dir(app_uuid)
        try:
            compose_text = await self.host.read_file(source_dir, "docker-compose.yaml")
            env_text = await self.host.read_file(source_dir, ".env", missing_ok=True)
        except DockerEngineError as exc:
            raise ImporterError(f"Could not read the Coolify app files: {exc.message}", 502) from exc

        base: dict[str, Any] = {
            "project": project, "source_project": app_uuid, "source_dir": source_dir,
        }
        try:
            # Freeze fallback decisions in the plan for stage and cutover rebuilds.
            while True:
                try:
                    _, detected = self._build(base, compose_text, env_text, stage=False)
                    break
                except MissingRoutePort as missing:
                    ref = missing.image
                    if missing.postgres_stack and image_repository(ref) in {"kong", "kong-gateway"}:
                        ref = await self.host.running_image(app_uuid, missing.service)
                        base.setdefault("kong_images", {})[missing.service] = ref
                    port = await self.host.route_port(ref)
                    if port is None:
                        raise
                    base.setdefault("image_ports", {})[missing.image] = port
            if detected.routes:
                base["routes"] = await self._allocate_routes(session, detected)
            _, first = self._build(base, compose_text, env_text, stage=False)
            if first.postgres_services:
                for svc in sorted(first.kong_services):
                    if svc not in base.get("kong_images", {}):
                        base.setdefault("kong_images", {})[svc] = await self.host.running_image(app_uuid, svc)
        except DockerEngineError as exc:
            raise ImporterError("Could not verify the running Kong image.", 409) from exc
        except ComposeImportError as exc:
            raise ImporterError(str(exc), 422) from exc
        # A locally built image that is missing means Coolify never built or ran that
        # service. A background worker in that state is not part of the live app, so it
        # is left out of both stacks; anything else is a hard stop.
        skip: list[str] = []
        built: dict[str, str] = {}
        for svc, ref in first.locally_built.items():
            if svc in base.get("kong_images", {}):
                continue
            if await self.host.image_exists(ref):
                built[svc] = ref
            elif svc in first.background:
                skip.append(svc)
            else:
                raise ImporterError(f"Image {ref} for {svc} is not on this host.", 422)
        exclude = sorted(stage_exclude) if stage_exclude is not None else sorted(set(first.background) - first.postgres_services)
        exclude = [svc for svc in exclude if svc not in skip]
        overrides = {svc: _imported_tag(project, svc, ref) for svc, ref in built.items()}
        overrides.update(base.get("kong_images") or {})
        run_like = {
            **base, "skip": sorted(skip), "stage_exclude": exclude, "image_overrides": overrides,
        }
        try:
            _, prod = self._build(run_like, compose_text, env_text, stage=False)
            _, staged = self._build(run_like, compose_text, env_text, stage=True)
        except ComposeImportError as exc:
            raise ImporterError(str(exc), 422) from exc

        warnings = list(prod.warnings)
        for svc in skip:
            warnings.append(
                f"{svc}: never built or run by Coolify (no image on this host); left out of "
                "the import, as it is not part of the running app today"
            )
        for svc, ref in prod.images.items():
            if svc not in prod.locally_built and svc not in base.get("kong_images", {}) and not await self.host.image_exists(ref):
                warnings.append(f"{svc}: image {ref} is not local and will be pulled")
        volumes: list[dict[str, Any]] = []
        stage_names = {v.key: v.target_name for v in staged.volumes}
        run_id = str(uuid4())
        if prod.postgres_keys:
            warnings.append("PostgreSQL requires a verified isolated restore for stage; automated cutover is disabled.")
        for vol in prod.volumes:
            protected = vol.key in prod.postgres_keys
            size = None if protected else await self.host.volume_size(vol.source_name)
            if (protected and not await self.host.volume_exists(vol.source_name)) or (
                not protected and size is None
            ):
                raise ImporterError(f"Volume {vol.source_name} does not exist.", 422)
            volumes.append(
                {
                    "key": vol.key,
                    "source": vol.source_name,
                    "target": vol.target_name,
                    "stage_target": stage_names.get(vol.key, ""),
                    "size_bytes": size,
                    **({"stage_restore": f"tetra-pg-restore-{run_id}-{vol.key}"}
                       if vol.key in prod.postgres_keys else {}),
                }
            )

        await self._ensure_nothing_there(session, tenant_id, app_uuid, project, volumes)

        if base.get("routes"):
            proxy = await self.host.coolify_proxy_url()
            if proxy is None:
                raise ImporterError(
                    "This app is served through Coolify's proxy, but coolify-proxy has no "
                    "loopback HTTPS port to read the live answer from.", 422,
                )
            base["coolify_proxy"] = proxy
            run_like["coolify_proxy"] = proxy
            for route in base["routes"]:
                warnings.append(
                    f"{route['service']} is served through Coolify's proxy; after cutover point "
                    f"nginx for {', '.join(route['hosts'])} at http://127.0.0.1:{route['host_port']}"
                )

        coolify_info = await self._coolify_info(app_uuid)
        if coolify_info.get("auto_deploy"):
            warnings.append(
                "Coolify auto-deploy is on for this app; disable it before cutover so a git "
                "push does not start the old stack again."
            )
        elif coolify_info and coolify_info.get("auto_deploy") is None:
            warnings.append(
                "Could not confirm Coolify auto-deploy is off; check it in Coolify before "
                "cutover so a git push does not start the old stack again."
            )

        summary = {
            **run_like,
            "files_dir": self._files_dir(project),
            "stage_project": trial_stack(project),
            "stage_port_offset": STAGE_PORT_OFFSET,
            "services": prod.services,
            "background": first.background,
            "locally_built": built,
            "ports": [
                {
                    "service": p.service,
                    "host_ip": p.host_ip,
                    "host_port": p.host_port,
                    "container_port": p.container_port,
                }
                for p in prod.ports
            ],
            "volumes": volumes,
            "binds": sorted({b.rel_path for b in prod.binds}),
            "warnings": warnings,
            "coolify": coolify_info,
        }
        run = ImportRun(
            id=run_id,
            tenant_id=tenant_id,
            source="coolify",
            source_ref=app_uuid,
            project=project,
            state=IMPORT_PLANNED,
            summary=summary,
            secret_blob=encrypt(json.dumps({"compose": compose_text, "env": env_text})),
            created_by=actor,
            log=f"[{_now()}] planned by {actor}\n",
        )
        session.add(run)
        session.add(
            AuditEvent(tenant_id=tenant_id, actor_email=actor, action="import.plan", target=project, details=app_uuid)
        )
        await session.flush()
        return run

    async def _allocate_routes(self, session: AsyncSession, detected: ImportPlan) -> list[dict[str, Any]]:
        """Pick a free loopback port (and stage port) for every routed service. One of an app that was
        removed isn't free: the operator's nginx may still lead its old address there."""
        taken: set[int] = set()
        for summary in await session.scalars(
            select(ImportRun.summary).where(ImportRun.state != IMPORT_ROLLED_BACK)
        ):
            for route in (summary or {}).get("routes") or []:
                taken.add(int(route["host_port"]))
        routes: list[dict[str, Any]] = []
        for route in detected.routes:
            for port in ROUTE_PORT_RANGE:
                if port in taken:
                    continue
                if await self.probe(port) == "closed" and await self.probe(port + STAGE_PORT_OFFSET) == "closed":
                    taken.add(port)
                    routes.append(
                        {
                            "service": route.service,
                            "container_port": route.container_port,
                            "host_port": port,
                            "hosts": list(route.hosts),
                        }
                    )
                    break
            else:
                raise ImporterError("No free loopback port for a routed service.", 503)
        return routes

    async def _ensure_free(
        self, session: AsyncSession, tenant_id: str, app_uuid: str, project: str
    ) -> None:
        if is_reserved(project):
            raise ImporterError("A name can't end in _domains. Choose another name.", 422)
        if is_cleared_away(project):
            raise ImporterError(OF_THE_PANEL, 422)
        if await stack_owner(session, project) is not None:
            raise ImporterError(f"An engine app named '{project}' already exists.", 409)
        for name in (project, trial_stack(project)):
            await self._ensure_still_free(session, tenant_id, app_uuid, name)
        await self._ensure_only_one(session, app_uuid)

    @staticmethod
    async def _ensure_only_one(session: AsyncSession, app_uuid: str, *, but: str = "") -> None:
        """Two imports of one app would write into the same volumes, and one that fails would start
        Coolify's containers beside the live copy."""
        active = await session.scalar(
            select(ImportRun).where(
                ImportRun.source_ref == app_uuid, ImportRun.id != but,
                ImportRun.state.in_(IMPORT_BUSY_STATES | {IMPORT_LIVE}),
            )
        )
        if active is not None:
            raise ImporterError(
                f"Import run {active.id} for this app is {active.state}.", 409
            )

    @staticmethod
    async def _ensure_still_free(
        session: AsyncSession, tenant_id: str, app_uuid: str, name: str
    ) -> None:
        """Before anything is stopped, copied or started under it. A step holds its names from the
        moment it was asked for, so nobody can take them after this."""
        if reason := await why_taken(session, tenant_id, name, but_import=(tenant_id, app_uuid)):
            raise ImporterError(reason, 409)

    async def _ensure_nothing_there(
        self, session: AsyncSession, tenant_id: str, app_uuid: str, project: str,
        volumes: list[dict[str, Any]],
    ) -> set[str]:
        """The import replaces the containers under its names, and its copy empties the volumes it
        goes to. What is there may only be from an import of the same app, whose runs are the answer.
        Asked at the plan, which holds nothing and may be old, and again when a step has its names."""
        own = await self._runs_under_way(session, tenant_id, app_uuid, project)
        try:
            theirs = await self._strangers(
                {project, trial_stack(project)},
                {name for vol in volumes for name in (vol["target"], vol["stage_target"]) if name}, own,
            )
        except DockerEngineError as exc:
            raise ImporterError(f"Could not look at what the server has: {exc.message}", 502) from exc
        if theirs:
            logger.warning("import as '%s' is refused: the server has %s", project, ", ".join(sorted(theirs)))
            # What is in the way may be data of the team's own removed app, which it can delete.
            reason = await why_taken(session, tenant_id, project, but_import=(tenant_id, app_uuid))
            raise ImporterError(reason or taken(project), 409)
        return own

    async def _strangers(self, stacks: set[str], volumes: set[str], own: set[str]) -> set[str]:
        """Which of these names have something on the server that isn't from one of these runs. The
        volume `b_c` of an app `a` is called like `c` of an app `a_b`. The importer makes its volumes
        itself, so one that Compose made is an app's."""
        found = {stack for stack, runs in (await self.host.stacks_there()).items() if stack in stacks and runs - own}
        for name, (stack, run) in (await self.host.volumes_there()).items():
            if stack in stacks or (name in volumes and (stack or run not in own)):
                found.add(name)
        return found

    @staticmethod
    async def _runs_under_way(
        session: AsyncSession, tenant_id: str, app_uuid: str, project: str
    ) -> set[str]:
        """The imports of an app under this name. Not those that have come to an end: the app can be
        removed then, and its data be kept."""
        return set(await session.scalars(
            select(ImportRun.id).where(
                ImportRun.tenant_id == tenant_id, ImportRun.project == project,
                ImportRun.source_ref == app_uuid,
                ImportRun.state.not_in((IMPORT_FINALIZED, IMPORT_ENDED)),
            )
        ))

    async def _still_ours(self, session: AsyncSession, run: ImportRun) -> bool:
        """The imported app may have been removed, and its name be another app's by now."""
        holder = await name_holder(session, run.project, but_import=(run.tenant_id, run.source_ref))
        return holder is None or await self._app_is_there(session, run)

    @staticmethod
    async def _app_is_there(session: AsyncSession, run: ImportRun) -> bool:
        """The app this run brought, not one that another import of the same source did."""
        if await stack_owner(session, run.project) != run.tenant_id:
            return False
        return await session.scalar(
            select(Deployment.id).where(
                Deployment.tenant_id == run.tenant_id, Deployment.project == run.project,
                Deployment.builder == BUILDER_IMPORT, Deployment.removed_at.is_(None),
                Deployment.log.contains(_brought_by(run)),
            ).limit(1)
        ) is not None

    async def _coolify_info(self, app_uuid: str) -> dict[str, Any]:
        if self.coolify is None or not self.coolify.is_configured():
            return {}
        try:
            raw = await self.coolify.get_application_raw(app_uuid)
        except ProviderAPIError as exc:
            return {"error": str(exc)[:200]}
        # Coolify's OpenAPI documents is_auto_deploy_enabled only as a write field;
        # GET may return it top-level, under `settings`, or not at all (None = unknown).
        settings = raw.get("settings") if isinstance(raw.get("settings"), dict) else {}
        auto = raw.get("is_auto_deploy_enabled", settings.get("is_auto_deploy_enabled"))
        return {
            "name": raw.get("name", ""),
            "fqdn": raw.get("fqdn", ""),
            "status": raw.get("status", ""),
            "auto_deploy": None if auto is None else bool(auto),
        }

    # ── actions ──────────────────────────────────────────────────────────────

    async def request(
        self, session: AsyncSession, *, tenant_id: str, actor: str, run_id: str, action: str
    ) -> ImportRun:
        """Validate and claim the run for ``action``; the caller then runs ``execute``."""
        if action not in _ALLOWED_FROM:
            raise ImporterError(f"Unknown action '{action}'.", 400)
        if not self.settings.enable_provider_actions:
            raise ImporterError("Provider actions are disabled (ENABLE_PROVIDER_ACTIONS).", 403)
        run = await self.get_run(session, tenant_id, run_id)
        # The state says which names the import holds. Whoever is taking one of them right now
        # either sees that, or is seen by the step.
        await QuotaService(session, tenant_id).wait_turn()
        await session.refresh(run)
        if run.state not in _ALLOWED_FROM[action]:
            raise ImporterError(f"Cannot {action} a run that is {run.state}.", 409)
        if run.state != IMPORT_LIVE:
            await self._ensure_only_one(session, run.source_ref, but=run.id)
        if action == ACTION_CUTOVER:
            self._guard_postgres_cutover(run)
        run.state = _BUSY_STATE[action]
        run.error = ""
        run.log += f"[{_now()}] {action} requested by {actor}\n"
        session.add(
            AuditEvent(tenant_id=tenant_id, actor_email=actor, action=f"import.{action}", target=run.project, details=run.id)
        )
        await session.flush()
        return run

    async def execute(self, run_id: str, action: str) -> None:
        async with self.session_factory() as session:
            run = await session.get(ImportRun, run_id)
            if run is None:
                return
            step = {
                ACTION_STAGE: self._stage,
                ACTION_CUTOVER: self._cutover,
                ACTION_ROLLBACK: self._rollback,
                ACTION_FINALIZE: self._finalize,
            }[action]
            try:
                await step(session, run)
            except Exception as exc:  # noqa: BLE001 — every failure must land on the run
                message = getattr(exc, "message", None) or str(exc) or type(exc).__name__
                logger.exception("import %s %s failed", action, run_id)
                if action == ACTION_FINALIZE and not await self._app_is_there(session, run):
                    return await self._end(session, run)
                # A failed finalize leaves the app live on the engine exactly as before; marking
                # it "failed" would re-open stage/cutover against a live app.
                run.state = IMPORT_LIVE if action == ACTION_FINALIZE else IMPORT_FAILED
                run.error = message[:1000]
                await self._log(session, run, f"FAILED: {message}")

    # ── After a restart of the panel ─────────────────────────────────────────

    async def recover(self, run_ids: list[str]) -> None:
        """End what a restart cut off, so that it can be asked for again. During a cutover the
        site is down: Coolify's containers are started again."""
        try:
            async with asyncio.timeout(RECOVERY_SECONDS):
                await self.host.stop_helpers()
        except Exception:  # noqa: BLE001 — the site matters more
            logger.exception("copies from before the restart couldn't be stopped")
        for run_id in run_ids:
            try:
                async with self.session_factory() as session:
                    run = await session.get(ImportRun, run_id)
                    if run is not None:
                        await self._end_cut_off(session, run)
            except Exception:  # noqa: BLE001 — the others still get their turn
                logger.exception("import %s couldn't be ended after a restart", run_id)

    async def _end_cut_off(self, session: AsyncSession, run: ImportRun) -> None:
        if run.state == IMPORT_FINALIZING and not await self._app_is_there(session, run):
            return await self._end(session, run)
        error = "The panel restarted before this was done. Start it again."
        state = IMPORT_LIVE if run.state == IMPORT_FINALIZING else IMPORT_FAILED
        if run.state == IMPORT_ROLLING_BACK:
            # Either of the two may serve now. Called live, it could be finalized, which removes
            # Coolify's containers.
            await self._log(session, run, "the panel restarted during the rollback; going on with it")
            try:
                async with asyncio.timeout(RECOVERY_SECONDS):
                    return await self._rollback(session, run)
            except Exception as exc:  # noqa: BLE001 — whatever it was, somebody has to look
                logger.exception("the rollback of import %s couldn't be ended", run.id)
                why = getattr(exc, "message", None) or str(exc) or type(exc).__name__
                error = f"The panel restarted during the rollback, and it couldn't be ended. {why}"
        if run.state == IMPORT_CUTTING_OVER:
            await self._log(session, run, "the panel restarted during the cutover; restoring Coolify")
            error = "The panel restarted during the cutover. Coolify serves the app again."
            try:
                async with asyncio.timeout(RECOVERY_SECONDS):
                    await self._restore_source(session, run)
            except Exception as exc:  # noqa: BLE001 — whatever it was, somebody has to look
                logger.exception("Coolify couldn't be restored for import %s", run.id)
                why = getattr(exc, "message", None) or str(exc) or type(exc).__name__
                error = (
                    "The panel restarted during the cutover, and Coolify's containers don't serve "
                    f"the app again. Start them by hand. {why}"
                )
        run.state, run.error = state, error[:1000]
        await self._log(session, run, f"FAILED: {error}")

    async def _log(self, session: AsyncSession, run: ImportRun, message: str) -> None:
        run.log += f"[{_now()}] {message}\n"
        await session.commit()

    def _secrets(self, run: ImportRun) -> tuple[str, str]:
        data = json.loads(decrypt(run.secret_blob))
        return data["compose"], data["env"]

    @staticmethod
    def _vhosts(run: ImportRun) -> dict[int, str]:
        """Routed host port → the hostname to send when probing it."""
        return {int(r["host_port"]): r["hosts"][0] for r in run.summary.get("routes") or []}

    def _probe_ports(self, run: ImportRun) -> list[int]:
        return sorted({int(p["host_port"]) for p in run.summary.get("ports", [])})

    async def _snapshot(self, run: ImportRun, offset: int = 0) -> dict[str, str]:
        """What each published port answers directly (routed ports with their Host header)."""
        vhosts = self._vhosts(run)
        out: dict[str, str] = {}
        for port in self._probe_ports(run):
            vhost = vhosts.get(port)
            out[str(port)] = await (
                self.probe(port + offset, vhost=vhost) if vhost else self.probe(port + offset)
            )
        return out

    async def _source_snapshot(self, run: ImportRun) -> dict[str, str]:
        """What the Coolify app answers: routed ports are read through Coolify's proxy."""
        out = {}
        vhosts = self._vhosts(run)
        proxy = run.summary.get("coolify_proxy") or ""
        for port in self._probe_ports(run):
            if port in vhosts:
                out[str(port)] = await self.upstream_probe(proxy, vhosts[port])
            else:
                out[str(port)] = await self.probe(port)
        return out

    async def _wait_for(
        self,
        snapshot: Callable[[], Awaitable[dict[str, str]]],
        expected: dict[str, str],
    ) -> dict[str, str]:
        """Poll until each port answers like ``expected`` (ports expected closed are skipped)."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.wait_seconds
        current: dict[str, str] = {}
        while True:
            current = await snapshot()
            if all(
                current.get(port) == want
                for port, want in expected.items()
                if want != "closed"
            ):
                return current
            if loop.time() >= deadline:
                diff = {
                    p: f"{expected[p]} → {current.get(p)}"
                    for p in expected
                    if expected[p] != "closed" and current.get(p) != expected[p]
                }
                raise ImporterError(f"Ports did not come up as expected: {diff}", 504)
            await self.sleep(self.poll_seconds)

    async def _wait_closed(self, run: ImportRun, baseline: dict[str, str]) -> None:
        """Wait until the Coolify app stopped answering.

        A direct port must close. A routed port is behind Coolify's proxy, which keeps
        answering (502/404) once the container is gone, so it only has to stop giving
        its baseline answer.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.wait_seconds
        routed = {str(p) for p in self._vhosts(run)}
        while True:
            snap = await self._source_snapshot(run)
            if all(
                (v != baseline.get(port) if port in routed else v == "closed")
                for port, v in snap.items()
            ):
                return
            if loop.time() >= deadline:
                raise ImporterError(f"Source ports are still open after stop: {snap}", 504)
            await self.sleep(self.poll_seconds)

    async def _tag_images(self, session: AsyncSession, run: ImportRun) -> None:
        """Under names that the engine owns."""
        summary = run.summary
        for svc, ref in (summary.get("locally_built") or {}).items():
            target = summary["image_overrides"][svc]
            await self.host.tag_image(ref, target)
            await self._log(session, run, f"image {svc}: {ref} → {target}")

    async def _copy_files(self, session: AsyncSession, run: ImportRun, project: str) -> None:
        """The files and folders that the app mounts from its own folder."""
        summary = run.summary
        binds = summary.get("binds") or []
        if binds:
            await self.host.copy_files(summary["source_dir"], binds, self._files_dir(project))
            await self._log(session, run, f"copied files: {', '.join(binds)}")

    def _guard_postgres_cutover(self, run: ImportRun) -> None:
        # Re-detect from the frozen Compose, including legacy plans and retries.
        try:
            _, plan = self._build(run.summary, *self._secrets(run), stage=False)
        except ComposeImportError as exc:
            raise ImporterError(str(exc), 409) from exc
        if plan.postgres_services:
            raise ImporterError(
                "PostgreSQL cutover is disabled: the trial restore cannot prove a final write fence.", 409,
            )

    async def _stage(self, session: AsyncSession, run: ImportRun) -> None:
        summary = dict(run.summary)
        compose_text, env_text = self._secrets(run)
        stage_yaml, stage_plan = self._build(summary, compose_text, env_text, stage=True, run_id=run.id)
        restores: dict[str, tuple[str, dict[str, str]]] = {}
        stage_volumes = {vol.key: vol for vol in stage_plan.volumes}
        if stage_plan.postgres_services:
            pins = summary.get("kong_images") or {}
            if set(pins) != stage_plan.kong_services:
                raise ImporterError("Replan this import to pin the exact running Kong image.", 409)
            for svc, image in pins.items():
                if await self.host.running_image(run.source_ref, svc) != image:
                    raise ImporterError("The running Kong image changed; replan this import.", 409)
            live_names = {v["source"] for v in summary["volumes"]} | {v.source_name for v in stage_volumes.values()}
            dest_names = {v["target"] for v in summary["volumes"]} | {v.target_name for v in stage_volumes.values()}
            if live_names & dest_names:
                raise ImporterError("Stage volumes must not alias any live source volume.", 409)
            if len({v.target_name for v in stage_volumes.values()}) != len(stage_volumes):
                raise ImporterError("Duplicate stage volume targets.", 409)
            if await self.engine.existing_volumes([v.target_name for v in stage_volumes.values()]):
                raise ImporterError("Remove old trial volumes before restaging PostgreSQL.", 409)
            planned = {v["key"]: v for v in summary["volumes"]}
            for key in sorted(stage_plan.postgres_keys):
                vol = stage_volumes[key]
                restore = f"tetra-pg-restore-{run.id}-{key}"
                if (
                    planned.get(key, {}).get("stage_restore") != restore
                    or restore in live_names | dest_names
                    or planned[key]["source"] != vol.source_name
                ):
                    raise ImporterError("Replan this import to bind the PostgreSQL restore.", 409)
                labels = {
                    "tetra.import.tenant": run.tenant_id,
                    "tetra.import.run": run.id,
                    "tetra.import.source": vol.source_name,
                    "tetra.import.kind": "verified-postgres-restore",
                }
                await self.host.verify_restore(restore, labels)
                restores[key] = (restore, labels)
        await self._ensure_still_free(session, run.tenant_id, run.source_ref, summary["stage_project"])
        own = await self._ensure_nothing_there(
            session, run.tenant_id, run.source_ref, run.project, summary["volumes"]
        )
        await self._tag_images(session, run)
        try:
            await self.engine.remove_stack(summary["stage_project"])
        except DockerEngineError:
            pass
        await self._copy_files(session, run, summary["stage_project"])
        for vol in stage_volumes.values():
            if vol.key in restores:
                restore, labels = restores[vol.key]
                await self._log(session, run, f"copying isolated restore → {vol.target_name}")
                await self.host.copy_restore(restore, vol.target_name, labels, run_id=run.id)
                await self._log(session, run, f"copied isolated restore → {vol.target_name}")
            else:
                await self._log(session, run, f"copying {vol.source_name} → {vol.target_name} (live copy)")
                await self.host.copy_volume(vol.source_name, vol.target_name, run_id=run.id, earlier=own)
        await self._log(session, run, f"starting {summary['stage_project']}")
        await self.engine.deploy_stack(summary["stage_project"], stage_yaml)
        baseline = await self._source_snapshot(run)
        await self._log(session, run, f"live answers: {baseline}")
        result = await self._wait_for(
            lambda: self._snapshot(run, STAGE_PORT_OFFSET), baseline
        )
        summary["baseline"] = baseline
        summary["stage_probe"] = result
        run.summary = summary
        run.state = IMPORT_STAGED
        await self._log(
            session, run,
            f"trial copy matches live on ports +{STAGE_PORT_OFFSET}: {result}",
        )

    async def _cutover(self, session: AsyncSession, run: ImportRun) -> None:
        self._guard_postgres_cutover(run)
        summary = dict(run.summary)
        compose_text, env_text = self._secrets(run)
        prod_yaml, _ = self._build(summary, compose_text, env_text, stage=False, run_id=run.id)
        await self._ensure_still_free(session, run.tenant_id, run.source_ref, run.project)
        await self._ensure_nothing_there(
            session, run.tenant_id, run.source_ref, run.project, summary["volumes"]
        )
        baseline = await self._source_snapshot(run)
        if not any(v.startswith("http:") for v in baseline.values()):
            raise ImporterError(f"The Coolify app is not serving HTTP right now: {baseline}", 409)
        await self._log(session, run, f"live answers before cutover: {baseline}")
        await self._tag_images(session, run)

        source = summary["source_project"]
        stopped = False
        try:
            await self._log(session, run, f"stopping Coolify containers ({source})")
            await self.engine.stop_stack(source)
            stopped = True
            await self._wait_closed(run, baseline)
            # That took minutes. What an earlier run left holds its volumes, which go now.
            own = await self._ensure_nothing_there(
                session, run.tenant_id, run.source_ref, run.project, summary["volumes"]
            )
            if run.project in await self.host.stacks_there():
                await self.engine.remove_stack(run.project)
            await self._copy_files(session, run, run.project)
            for vol in summary["volumes"]:
                await self._log(session, run, f"copying {vol['source']} → {vol['target']}")
                await self.host.copy_volume(vol["source"], vol["target"], run_id=run.id, earlier=own)
            await self._log(session, run, f"starting {run.project} on the original ports")
            await self.engine.deploy_stack(run.project, prod_yaml)
            result = await self._wait_for(lambda: self._snapshot(run), baseline)
        except Exception as exc:
            if stopped:
                await self._log(session, run, f"cutover failed ({exc}); restoring Coolify")
                await self._restore_source(session, run)
                raise ImporterError(f"{getattr(exc, 'message', exc)} — rolled back to Coolify") from exc
            raise

        await self._register(session, run)
        summary["baseline"] = baseline
        summary["cutover_probe"] = result
        run.summary = summary
        run.state = IMPORT_LIVE
        await self._log(session, run, f"LIVE on the engine: {result}")
        for route in summary.get("routes") or []:
            await self._log(
                session, run,
                f"ACTION NEEDED: point nginx for {', '.join(route['hosts'])} at "
                f"http://127.0.0.1:{route['host_port']} (it still proxies to Coolify)",
            )
        await self._teardown_stage(session, run)

    async def _restore_source(self, session: AsyncSession, run: ImportRun) -> None:
        try:
            if await self._is_ours_to_stop(session, run):
                await self.engine.stop_stack(run.project)
        except DockerEngineError as exc:
            await self._log(session, run, f"{run.project} couldn't be stopped: {exc.message}")
        await self.engine.start_stack(run.summary["source_project"])
        baseline = run.summary.get("baseline") or {}
        if baseline:
            await self._wait_for(lambda: self._source_snapshot(run), baseline)
        await self._log(session, run, "Coolify containers are serving again")

    async def _is_ours_to_stop(self, session: AsyncSession, run: ImportRun) -> bool:
        """What runs under the app's name. A switch that failed has no app on record yet, and an app
        from before containers were marked has only that."""
        if await self._app_is_there(session, run):
            return True
        runs = (await self.host.stacks_there()).get(run.project)
        if not runs:
            return False
        own = await self._runs_under_way(session, run.tenant_id, run.source_ref, run.project)
        if runs <= own and await self._still_ours(session, run):
            return True
        await self._log(session, run, f"{run.project} isn't this import's any more; it is left alone")
        return False

    async def _rollback(self, session: AsyncSession, run: ImportRun) -> None:
        await self._log(
            session, run,
            "rolling back: changes written on the engine since cutover are NOT copied back",
        )
        await self._restore_source(session, run)
        if await self._still_ours(session, run):
            await session.execute(
                delete(TenantResource).where(
                    TenantResource.tenant_id == run.tenant_id,
                    TenantResource.provider == PROVIDER_DOCKER,
                    TenantResource.resource_type == RESOURCE_TYPE_APP,
                    TenantResource.external_id == run.project,
                )
            )
            await session.execute(
                delete(Deployment).where(
                    Deployment.tenant_id == run.tenant_id,
                    Deployment.project == run.project,
                    Deployment.builder == BUILDER_IMPORT,
                )
            )
        run.state = IMPORT_ROLLED_BACK
        await self._log(session, run, "rolled back; Coolify serves")

    async def _finalize(self, session: AsyncSession, run: ImportRun) -> None:
        """End the migration: remove the stopped Coolify containers, keep their volumes.

        Only once the engine copy answers like it did at cutover. Afterwards rollback is no
        longer offered (there is nothing to start again); the kept volumes are listed so an
        operator can still recover data by hand, and removed separately when no longer needed.
        """
        summary = dict(run.summary)
        source = summary["source_project"]
        expected = summary.get("cutover_probe") or {}
        if not expected:
            raise ImporterError("This run has no cutover record to check the live app against.", 409)
        if not await self._app_is_there(session, run):
            return await self._end(session, run)
        await self._log(session, run, "checking the engine copy still answers like at cutover")
        current = await self._wait_for(lambda: self._snapshot(run), expected)
        await self._log(session, run, f"live answers: {current}")
        if not await self._app_is_there(session, run):  # That took minutes.
            return await self._end(session, run)

        await self._log(session, run, f"removing the stopped Coolify containers ({source})")
        await self.engine.remove_stack(source, volumes=False)
        kept = [vol["source"] for vol in summary.get("volumes") or []]
        if kept:
            await self._log(session, run, f"kept the Coolify volumes: {', '.join(kept)}")
        summary["finalized_at"] = _now()
        run.summary = summary
        run.state = IMPORT_FINALIZED
        await self._log(session, run, "FINALIZED: served by the engine; rollback is no longer possible")

    async def _end(self, session: AsyncSession, run: ImportRun) -> None:
        """Something else may answer at its ports, such as Coolify's containers, started by hand."""
        run.state = IMPORT_ENDED
        await self._log(session, run, "ENDED: the app was removed, so nothing of Coolify's is touched")

    async def _register(self, session: AsyncSession, run: ImportRun) -> None:
        exists = await session.scalar(
            select(TenantResource).where(
                TenantResource.tenant_id == run.tenant_id,
                TenantResource.provider == PROVIDER_DOCKER,
                TenantResource.resource_type == RESOURCE_TYPE_APP,
                TenantResource.external_id == run.project,
            )
        )
        if exists is None:
            session.add(
                TenantResource(
                    tenant_id=run.tenant_id,
                    provider=PROVIDER_DOCKER,
                    resource_type=RESOURCE_TYPE_APP,
                    external_id=run.project,
                    display_name=f"{run.project} (imported from Coolify)",
                )
            )
        await forget_app(session, run.tenant_id, run.project)
        fqdn = (run.summary.get("coolify") or {}).get("fqdn", "") or ""
        domain = fqdn.split(",")[0].removeprefix("https://").removeprefix("http://").strip("/")
        routes = run.summary.get("routes") or []
        if not domain and routes:
            domain = routes[0]["hosts"][0]
        session.add(
            Deployment(
                tenant_id=run.tenant_id,
                project=run.project,
                status=STATUS_READY,
                builder=BUILDER_IMPORT,
                image=_image(run),
                domain=domain[:255],
                port=int(routes[0]["host_port"]) if routes else 0,
                log=f"→ imported from Coolify app {run.source_ref} {_brought_by(run)}\n✓ running",
            )
        )
        await session.flush()

    async def _teardown_stage(self, session: AsyncSession, run: ImportRun) -> None:
        stage = run.summary["stage_project"]
        own = await self._runs_under_way(session, run.tenant_id, run.source_ref, run.project)
        holder = await name_holder(session, stage, but_import=(run.tenant_id, run.source_ref))
        try:
            if holder is not None or await self._strangers({stage}, set(), own):
                await self._log(session, run, f"{stage} isn't this import's any more; it is left alone")
                return
            await self.engine.remove_stack(stage)
            for name, (_, made_by) in (await self.host.volumes_there()).items():
                if made_by in own and name.startswith(f"{stage}_"):
                    await self.host.remove_volume(name)
            if run.summary.get("binds"):
                await self.host.remove_dir(self.stacks_dir, stage)
            await self._log(session, run, "removed the trial copy")
            await self._plan_again(session, run)
        except DockerEngineError as exc:
            await self._log(session, run, f"could not remove the trial copy: {exc.message}")


    async def _plan_again(self, session: AsyncSession, run: ImportRun) -> None:
        """Other runs of the same import had the same trial copy, and would hold its name for good."""
        for other in await session.scalars(
            select(ImportRun).where(
                ImportRun.tenant_id == run.tenant_id, ImportRun.source_ref == run.source_ref,
                ImportRun.project == run.project, ImportRun.state == IMPORT_STAGED, ImportRun.id != run.id,
            )
        ):
            other.state = IMPORT_PLANNED
            other.log += f"[{_now()}] planned again: the trial copy went when run {run.id} was cut over\n"
        await session.commit()


async def recover_interrupted(importer: CoolifyImporter | None = None) -> None:
    """At startup. Coolify can take minutes to serve again, so that goes on beside the panel."""
    importer = importer or CoolifyImporter()
    if not importer.settings.enable_provider_actions:
        return
    async with importer.session_factory() as session:
        cut_off = list(
            await session.scalars(select(ImportRun.id).where(ImportRun.state.in_(IMPORT_BUSY_STATES)))
        )
    if cut_off:
        spawn_background(importer.recover(cut_off))
