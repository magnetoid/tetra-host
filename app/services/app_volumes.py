"""The folders that an app from Git keeps through its deploys.

A row says what the next version gets. The Docker volume is made at that deploy
(``app/services/volume_filling.py``), and what runs now can differ until then.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AppVolume
from app.services.quota import QuotaService

MOST = 10
_LONGEST_FOLDER = 200
_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,29}")
# The system's own. An app couldn't start without them.
_SYSTEM = ("/proc", "/sys", "/dev", "/etc", "/bin", "/usr", "/lib")


class VolumeProblem(Exception):
    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.message, self.code = message, code


@dataclass(frozen=True, slots=True)
class Volume:
    name: str
    path: str
    used: bool = False
    attached: bool = True
    copying: bool = False

    def docker_name(self, stack: str) -> str:
        """As Compose calls it."""
        return f"{stack}_{self.name}"


def clean_name(value: str) -> str:
    if not _NAME.fullmatch(value):
        raise VolumeProblem(
            "A volume's name has at most 30 lowercase letters, digits and dashes, and starts with a "
            "letter or a digit.", 422,
        )
    return value


def within(folder: str, other: str) -> bool:
    """Whether ``folder`` is ``other`` or inside it."""
    return folder == other or folder.startswith(f"{other}/")


def clean_path(value: str) -> str:
    """The folder, written one way."""
    value = value.strip()
    parts = [part for part in value.split("/") if part]
    folder = "/" + "/".join(parts)
    if not value.startswith("/") or not parts:
        raise VolumeProblem("Enter the whole folder in the app, such as /app/uploads.", 422)
    if {".", ".."} & set(parts) or re.search(r"[,:$\\\x00-\x1f\x7f]", folder):
        raise VolumeProblem("This folder can't be kept. Leave out dots, commas, colons and $.", 422)
    if len(folder) > _LONGEST_FOLDER:
        raise VolumeProblem(f"A folder can have at most {_LONGEST_FOLDER} characters.", 422)
    if system := next((s for s in _SYSTEM if within(folder, s)), None):
        raise VolumeProblem(f"{system} belongs to the system. Choose a folder of the app.", 422)
    return folder


def _seen(row: AppVolume) -> Volume:
    return Volume(row.name, row.path, used=row.used, attached=row.attached, copying=row.copying)


class AppVolumes:
    """Every method is by team. What changes something first waits until nobody else does."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _rows(self, tenant_id: str | None, project: str) -> list[AppVolume]:
        return list(await self.session.scalars(
            select(AppVolume)
            .where(AppVolume.tenant_id == (tenant_id or ""), AppVolume.project == project)
            .order_by(AppVolume.name)
            .execution_options(populate_existing=True)
        ))

    async def _to_change(
        self, tenant_id: str | None, project: str, name: str
    ) -> tuple[AppVolume, list[AppVolume]]:
        await QuotaService(self.session, tenant_id or "").wait_turn()
        rows = await self._rows(tenant_id, project)
        row = next((r for r in rows if r.name == name), None)
        if row is None:
            raise VolumeProblem("Volume not found.", 404)
        return row, [r for r in rows if r is not row]

    @staticmethod
    def _refuse_overlap(path: str, others: Iterable[AppVolume]) -> None:
        for other in others:
            if other.attached and (within(path, other.path) or within(other.path, path)):
                raise VolumeProblem(
                    f"The volume '{other.name}' already keeps {other.path}. Choose another folder.", 422
                )

    async def all(self, tenant_id: str | None, project: str) -> list[Volume]:
        return [_seen(row) for row in await self._rows(tenant_id, project)]

    async def add(self, tenant_id: str | None, project: str, name: str, path: str) -> Volume:
        name, path = clean_name(name), clean_path(path)
        await QuotaService(self.session, tenant_id or "").wait_turn()
        rows = await self._rows(tenant_id, project)
        if any(row.name == name for row in rows):
            raise VolumeProblem(f"This app already has a volume called '{name}'.", 409)
        if len(rows) >= MOST:
            raise VolumeProblem(f"An app can have at most {MOST} volumes.", 409)
        self._refuse_overlap(path, rows)
        row = AppVolume(
            tenant_id=tenant_id or "", project=project, name=name, path=path, attached=True, used=False,
            copying=False,
        )
        self.session.add(row)
        await self.session.flush()
        return _seen(row)

    async def move(self, tenant_id: str | None, project: str, name: str, path: str) -> Volume:
        path = clean_path(path)
        row, others = await self._to_change(tenant_id, project, name)
        if row.attached:
            self._refuse_overlap(path, others)
        row.path = path
        await self.session.flush()
        return _seen(row)

    async def attach(self, tenant_id: str | None, project: str, name: str) -> Volume:
        row, others = await self._to_change(tenant_id, project, name)
        self._refuse_overlap(row.path, others)
        row.attached = True
        await self.session.flush()
        return _seen(row)

    async def detach(self, tenant_id: str | None, project: str, name: str) -> Volume:
        row, _ = await self._to_change(tenant_id, project, name)
        row.attached = False
        await self.session.flush()
        return _seen(row)

    async def forget(self, tenant_id: str | None, project: str, name: str) -> None:
        row, _ = await self._to_change(tenant_id, project, name)
        if row.attached:
            raise VolumeProblem("Detach the volume first.", 409)
        await self.session.delete(row)
        await self.session.flush()

    async def _mark(self, tenant_id: str | None, project: str, names: Iterable[str], **what: bool) -> None:
        await self.session.execute(
            update(AppVolume)
            .where(
                AppVolume.tenant_id == (tenant_id or ""), AppVolume.project == project,
                AppVolume.name.in_(list(names)),
            )
            .values(**what)
        )

    async def mark_used(self, tenant_id: str | None, project: str, names: Iterable[str]) -> None:
        await self._mark(tenant_id, project, names, used=True)

    async def mark_copying(
        self, tenant_id: str | None, project: str, names: Iterable[str], copying: bool
    ) -> None:
        await self._mark(tenant_id, project, names, copying=copying)
