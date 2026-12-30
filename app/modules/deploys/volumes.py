"""The folders an app from Git keeps, for the people who look at them and change them."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AdminUser
from app.models.team import TEAM_MANAGERS
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.modules.deploys.records import preview_of
from app.services.app_origin import NOT_FROM_GIT, app_origin
from app.services.app_turns import (
    one_at_a_time,
    refuse_while_deployed,
    refuse_while_restored,
    volumes_change,
)
from app.services.app_volumes import AppVolumes, Volume, VolumeProblem, clean_name, clean_path
from app.services.docker_engine import LIST_STACKS_SECONDS, DockerEngine, DockerEngineError
from app.services.stack_names import name_holder, stack_owner
from app.services.tenant_resources import TenantResourceFilter

logger = logging.getLogger(__name__)

PREVIEW = "A preview has the volumes of its app, empty. Change them on the app."


@dataclass(frozen=True, slots=True)
class SeenVolume:
    """``None`` is unknown: Docker didn't answer."""

    name: str
    path: str
    attached: bool
    # The version that runs has it, at this folder.
    in_use: bool | None
    holds_files: bool | None


@dataclass(frozen=True, slots=True)
class SeenVolumes:
    from_git: bool
    preview: bool
    mounts: list[dict] = field(default_factory=list)
    volumes: list[SeenVolume] = field(default_factory=list)


def may_change(seen: SeenVolumes, admin: AdminUser) -> bool:
    return seen.from_git and not seen.preview and admin.role in TEAM_MANAGERS


def _refuse(message: str, code: int) -> VolumeProblem:
    return VolumeProblem(message, code)


class VolumesOfApp:
    def __init__(self, session: AsyncSession, tenant_id: str | None, project: str) -> None:
        settings = get_settings()
        self.session, self.tenant_id, self.project = session, tenant_id, project
        self.rows = AppVolumes(session)
        self.engine = DockerEngine(docker_bin=settings.docker_bin)
        self.actions_enabled = settings.enable_provider_actions

    async def see(self) -> SeenVolumes:
        """No container is started to find anything out. While files are copied Docker may not
        answer at all, and the names are still shown."""
        from_git = await self._from_git()
        preview = await preview_of(self.session, self.tenant_id, self.project)
        rows = await self.rows.all(self.tenant_id, preview.project if preview else self.project)
        # What Docker has under the name of an app that never went live isn't the app's.
        runs = await stack_owner(self.session, self.project) is not None
        try:
            mounts = await asyncio.wait_for(self.engine.stack_mounts(self.project), LIST_STACKS_SECONDS) if runs else []
            owners = await self._owners(rows) if rows else {}
        except TimeoutError:
            logger.info("volumes of '%s' not read: Docker is slow", self.project)
            mounts, owners = None, None
        return SeenVolumes(
            from_git=from_git, preview=preview is not None, mounts=mounts or [],
            volumes=[self._seen(row, mounts, owners) for row in rows],
        )

    def _seen(self, row: Volume, mounts: list[dict] | None, owners: dict[str, str] | None) -> SeenVolume:
        name = row.docker_name(self.project)
        in_use = None if mounts is None else any(
            m["name"] == name and m["destination"] == row.path for m in mounts
        )
        holds = None if owners is None else row.used and owners.get(name) == self.project
        return SeenVolume(row.name, row.path, row.attached, in_use, holds)

    async def _owners(self, rows: list[Volume]) -> dict[str, str]:
        return await asyncio.wait_for(
            self.engine.owners_of([row.docker_name(self.project) for row in rows]), LIST_STACKS_SECONDS
        )

    async def _from_git(self) -> bool:
        """Raises for an app of another team. One whose first deployment failed has no record in
        the plan, but it is this team's as long as nobody else has taken the name."""
        origin = await app_origin(self.session, self.tenant_id, self.project)
        holder = await name_holder(self.session, self.project)
        mine = origin is not None if holder is None else holder == (self.tenant_id or "")
        if not mine and not await TenantResourceFilter(self.session, self.tenant_id).is_resource_accessible(
            provider=PROVIDER_DOCKER, resource_type=RESOURCE_TYPE_APP, external_id=self.project
        ):
            raise _refuse("Your team has no app of this name.", 403)
        return mine and origin == "git"

    async def _to_change(self) -> None:
        if not self.actions_enabled:
            raise _refuse("Provider actions are disabled (ENABLE_PROVIDER_ACTIONS=false).", 403)
        if not await self._from_git():
            raise _refuse(NOT_FROM_GIT, 409)
        if await preview_of(self.session, self.tenant_id, self.project) is not None:
            raise _refuse(PREVIEW, 409)

    async def add(self, name: str, path: str) -> Volume:
        await self._to_change()
        wanted = Volume(clean_name(name), clean_path(path))
        if all(row.name != name for row in await self.rows.all(self.tenant_id, self.project)):
            # What is in a volume that no version has had counts as left from an interrupted copy,
            # and the next deployment would clear it. Asked before the row is written: whoever
            # writes holds up everybody else who does.
            try:
                there = await self._owners([wanted])
            except TimeoutError as exc:
                raise _refuse("The server didn't answer. Try again in a minute.", 503) from exc
            if there:
                logger.warning("'%s' can't have a volume '%s': Docker has one already", self.project, name)
                raise _refuse("The server already has data under this name. Choose another name.", 409)
        return await self.rows.add(self.tenant_id, self.project, name, path)

    async def change(self, name: str, *, path: str | None, attached: bool | None) -> list[tuple[str, Volume]]:
        """What was done, for the audit log."""
        async with volumes_change(self.project):
            await self._to_change()
            done = []
            if attached is False:
                done.append(("detach", await self.rows.detach(self.tenant_id, self.project, name)))
            if path is not None:
                done.append(("move", await self.rows.move(self.tenant_id, self.project, name, path)))
            if attached:
                done.append(("attach", await self.rows.attach(self.tenant_id, self.project, name)))
            if not done:
                raise _refuse("Say what to change: the folder, or whether the app has the volume.", 422)
            await self.session.commit()  # Before somebody else's turn, who may be deleting it.
        return done

    async def delete(self, name: str, *, confirm: str) -> None:
        """With its files. The row goes only if Docker's volume does, and after it: whoever writes
        to the database holds up everybody else who does, and Docker can take long."""
        await self._to_change()
        if confirm.strip() != name:
            raise _refuse("Type the name of the volume to delete its files.", 422)
        refuse_while_restored(self.project)
        refuse_while_deployed(self.project)
        async with one_at_a_time(self.project), volumes_change(self.project):
            await self._to_change()  # Somebody else can have the name by now.
            row = next((r for r in await self.rows.all(self.tenant_id, self.project) if r.name == name), None)
            if row is None:
                raise _refuse("Volume not found.", 404)
            if row.attached:
                raise _refuse("Detach the volume first.", 409)
            volume = Volume(name, "").docker_name(self.project)
            try:
                if any(m["name"] == volume for m in await self.engine.stack_mounts(self.project)):
                    raise _refuse("The running version still uses it. Deploy first.", 409)
                owned = (await self.engine.owners_of([volume])).get(volume) == self.project
                left = await self.engine.remove_volumes([volume]) if owned else []
            except DockerEngineError as exc:
                logger.warning("volume %s was not deleted: %s", volume, exc)
                left = [volume]
            if left:
                raise _refuse("The files couldn't be deleted. Try again.", 502)
            await self.rows.forget(self.tenant_id, self.project, name)
            await self.session.commit()
