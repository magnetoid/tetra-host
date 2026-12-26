"""`/api/v1/console/projects/{slug}/storage`: a project's file storage, Cloudflare R2 buckets.

The S3 credentials of a new bucket are answered once and kept nowhere. R2 doesn't tell a bucket's
size or files through this API, so the console shows the buckets and how to reach them.
"""

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_plugin
from app.db import DB_SESSION
from app.models.tenant_resource import PROVIDER_CLOUDFLARE, RESOURCE_TYPE_BUCKET, TenantResource
from app.modules.console.routes import get_console
from app.modules.console.service import ConsoleService
from app.modules.console.view import Out
from app.modules.reseller.service import ResellerError
from app.modules.reseller.storage_service import StorageService
from app.modules.workspaces.service import WorkspaceService
from app.services.audit import record
from app.services.http import ProviderAPIError

router = APIRouter(
    prefix="/api/v1/console/projects", tags=["api"], dependencies=[Depends(require_plugin("storage"))]
)

NOT_SET_UP = "File storage isn't set up on this platform yet."
NO_NAME = "Give the bucket a name."


class BucketOut(Out):
    """``name`` is the bucket's name at R2, ``label`` the one it was given here."""

    name: str
    label: str
    endpoint: str


class StorageOut(Out):
    """``unlinked`` are the team's buckets of no project. ``configured``: new ones can be made."""

    buckets: list[BucketOut]
    unlinked: list[BucketOut]
    configured: bool


class BucketMade(Out):
    """The credentials are shown this once."""

    bucket: BucketOut
    access_key_id: str
    secret_access_key: str


class StorageCard(Out):
    buckets: list[str]


class BucketIn(BaseModel):
    name: str


class Storage:
    def __init__(self, console: ConsoleService, session: AsyncSession) -> None:
        self.console = console
        self.session = session
        self.team = console.team
        self.service = StorageService(console.request)

    @property
    def endpoint(self) -> str:
        return self.service.client.s3_endpoint if self.service.is_configured() else ""

    @property
    def configured(self) -> bool:
        return self.service.is_configured() and bool(self.service.settings.enable_provider_actions)

    def _view(self, row: TenantResource) -> BucketOut:
        return BucketOut(
            name=row.external_id, label=row.display_name or row.external_id, endpoint=self.endpoint
        )

    async def project_id(self, slug: str) -> str:
        return (await self.console.find_project(slug)).id

    async def _rows(self, project_id: str | None) -> list[TenantResource]:
        """The project's buckets, or with None the team's buckets of no project."""
        linked = (
            TenantResource.project_id.is_(None) if project_id is None
            else TenantResource.project_id == project_id
        )
        return list(
            await self.session.scalars(
                select(TenantResource)
                .where(
                    TenantResource.tenant_id == self.team,
                    TenantResource.provider == PROVIDER_CLOUDFLARE,
                    TenantResource.resource_type == RESOURCE_TYPE_BUCKET,
                    linked,
                )
                .order_by(TenantResource.created_at)
            )
        )

    async def _owned(self, name: str) -> TenantResource:
        row = await self.session.scalar(
            select(TenantResource).where(
                TenantResource.tenant_id == self.team,
                TenantResource.provider == PROVIDER_CLOUDFLARE,
                TenantResource.resource_type == RESOURCE_TYPE_BUCKET,
                TenantResource.external_id == name,
            )
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Bucket not found.")
        return row

    async def _in(self, slug: str, name: str) -> TenantResource:
        row = await self._owned(name)
        if row.project_id != await self.project_id(slug):
            raise HTTPException(status_code=404, detail="Bucket not found.")
        return row

    def _record(self, action: str, slug: str, details: str) -> None:
        record(self.session, self.console.admin, action, f"{self.team}/{slug}", details)

    async def listing(self, slug: str) -> StorageOut:
        project_id = await self.project_id(slug)
        return StorageOut(
            buckets=[self._view(r) for r in await self._rows(project_id)],
            unlinked=[self._view(r) for r in await self._rows(None)],
            configured=self.configured,
        )

    async def card(self, slug: str) -> StorageCard:
        rows = await self._rows(await self.project_id(slug))
        return StorageCard(buckets=[r.display_name or r.external_id for r in rows])

    async def add(self, slug: str, payload: BucketIn) -> BucketMade:
        project_id = await self.project_id(slug)
        WorkspaceService.ensure_can_write(self.console.admin)
        label = " ".join(payload.name.split())[:60]
        if not label:
            raise HTTPException(status_code=422, detail=NO_NAME)
        if not self.configured:
            raise HTTPException(status_code=503, detail=NOT_SET_UP)
        try:
            out = await self.service.provision_bucket_for_tenant(
                self.session, self.team, name=label, project_id=project_id
            )
        except ResellerError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        except ProviderAPIError as exc:
            raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
        self._record("storage.create", slug, label)
        return BucketMade(
            bucket=self._view(await self._owned(out["name"])),
            access_key_id=out["access_key_id"], secret_access_key=out["secret_access_key"],
        )

    async def move(self, slug: str, name: str) -> BucketOut:
        row = await self._owned(name)
        project_id = await self.project_id(slug)
        WorkspaceService.ensure_can_write(self.console.admin)
        if row.project_id is not None and row.project_id != project_id:
            raise HTTPException(status_code=409, detail="This bucket belongs to another project.")
        row.project_id = project_id
        await self.session.flush()
        self._record("storage.move", slug, row.display_name or row.external_id)
        return self._view(row)

    async def remove(self, slug: str, name: str, confirm: str) -> None:
        row = await self._in(slug, name)
        WorkspaceService.ensure_can_write(self.console.admin)
        label = row.display_name or row.external_id
        if confirm.strip() not in {label, row.external_id}:
            raise HTTPException(
                status_code=422, detail=f"Type the bucket's name, {label}, to delete it."
            )
        try:
            await self.service.delete_bucket_for_tenant(
                self.session, self.team, row.external_id, with_files=True
            )
        except ResellerError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        except ProviderAPIError as exc:
            raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc
        self._record("storage.delete", slug, label)


def get_storage(
    console: ConsoleService = Depends(get_console, scope="function"), session: AsyncSession = DB_SESSION
) -> Storage:
    return Storage(console, session)


_Storage = Depends(get_storage)


@router.get("/{slug}/storage", response_model=StorageOut)
async def api_console_storage(slug: str, storage: Storage = _Storage) -> StorageOut:
    return await storage.listing(slug)


@router.post("/{slug}/storage", response_model=BucketMade, status_code=201)
async def api_console_add_bucket(slug: str, payload: BucketIn, storage: Storage = _Storage) -> BucketMade:
    return await storage.add(slug, payload)


@router.post("/{slug}/storage/{name}/move", response_model=BucketOut)
async def api_console_move_bucket(slug: str, name: str, storage: Storage = _Storage) -> BucketOut:
    """A bucket of no project comes into this one."""
    return await storage.move(slug, name)


@router.delete("/{slug}/storage/{name}", status_code=204, response_class=Response)
async def api_console_delete_bucket(
    slug: str, name: str, confirm: str = "", storage: Storage = _Storage
) -> Response:
    """Its files go with it, so its name has to be typed."""
    await storage.remove(slug, name, confirm)
    return Response(status_code=204)


@router.get("/{slug}/cards/storage", response_model=StorageCard)
async def api_console_storage_card(slug: str, storage: Storage = _Storage) -> StorageCard:
    return await storage.card(slug)
