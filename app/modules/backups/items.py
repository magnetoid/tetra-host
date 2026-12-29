"""What is backed up of an app: each database in it, and the files in its volumes.

Folders of the server that an app uses aren't here. They are the panel's, and in its own backup.
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Environment, PreviewEnv, TenantResource, WorkspaceApp
from app.models.backup import FILES
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.models.workspace import ENV_PREVIEW, KIND_APP
from app.services.app_databases import LABELS, AppDatabase, data_folder, found_database
from app.services.docker_engine import DockerEngine
from app.services.stack_names import is_reserved

# A new version of an app while it starts, beside the present one.
_STARTING = "_next-"


@dataclass(frozen=True, slots=True)
class BackupItem:
    key: str
    kind: str
    label: str
    service: str
    # What is copied. For a database, where its data is, to know how large it is.
    volume: str = ""
    database: AppDatabase | None = None


async def items_of(engine: DockerEngine, stack: str) -> list[BackupItem]:
    """Databases first: they are copied before an app is paused for its files."""
    databases: dict[str, BackupItem] = {}
    files: dict[str, BackupItem] = {}
    data_of_databases: set[str] = set()
    for container in await engine.inspect_stack(stack):
        config = container.get("Config") or {}
        service = str((config.get("Labels") or {}).get("com.docker.compose.service") or "")
        volumes = {
            str(m.get("Destination") or ""): str(m.get("Name") or "")
            for m in container.get("Mounts") or []
            if m.get("Type") == "volume" and m.get("Name")
        }
        env = dict(line.partition("=")[::2] for line in config.get("Env") or [])
        database = found_database(str(config.get("Image") or ""), env, volumes)
        if database is not None:
            folder = data_folder(database.kind, volumes)
            volume = volumes.pop(folder) if folder else ""
            data_of_databases.add(volume)
            databases[service] = BackupItem(
                key=f"database:{service}", kind=database.kind, service=service, volume=volume,
                label=f"{service} ({LABELS[database.kind]})", database=database,
            )
        for folder, volume in sorted(volumes.items()):
            files.setdefault(
                volume,
                BackupItem(
                    key=f"files:{volume}", kind=FILES, service=service, volume=volume,
                    label=f"{service} files, {folder}",
                ),
            )
    kept = [item for volume, item in files.items() if volume not in data_of_databases]
    return [
        *(databases[name] for name in sorted(databases)), *sorted(kept, key=lambda i: i.label)
    ]


async def stacks_in(session: AsyncSession, tenant_id: str, environment_id: str) -> list[str]:
    """The apps of an environment. Previews, and what the panel runs beside an app, aren't. Nor one
    that never went live: what is on the server under its name isn't its own."""
    on_the_server = select(TenantResource.external_id).where(
        TenantResource.tenant_id == tenant_id, TenantResource.provider == PROVIDER_DOCKER,
        TenantResource.resource_type == RESOURCE_TYPE_APP,
    )
    names = await session.scalars(
        select(WorkspaceApp.external_id)
        .join(Environment, Environment.id == WorkspaceApp.environment_id)
        .where(
            WorkspaceApp.tenant_id == tenant_id,
            WorkspaceApp.environment_id == environment_id,
            WorkspaceApp.kind == KIND_APP,
            Environment.kind != ENV_PREVIEW,
            WorkspaceApp.external_id.in_(on_the_server),
            WorkspaceApp.external_id.not_in(select(PreviewEnv.preview_project)),
        )
        .order_by(WorkspaceApp.external_id)
    )
    return [name for name in names if not is_reserved(name) and _STARTING not in name]
