"""An app's environment variables. Their values are encrypted in the database."""

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, AppEnvVar
from app.modules.workspaces.references import (
    ServiceReferenceError,
    ServiceReferences,
    find_references,
)
from app.services.audit import record
from app.services.docker_engine import DockerEngineError
from app.services.secrets import can_read, decrypt, encrypt

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Nixpacks runs on the server, would read the file this names and show it in its errors.
_NOT_FOR_BUILDS = {"NIXPACKS_CONFIG_FILE"}


class VariablesProblem(DockerEngineError):
    """A version can't start, because one of its variables has no value."""


@dataclass(frozen=True, slots=True)
class NewValue:
    key: str
    value: str
    is_secret: bool = False
    is_build_time: bool = False


class AppVariables:
    def __init__(self, session: AsyncSession, tenant_id: str | None, project: str) -> None:
        self.session, self.tenant_id, self.project = session, tenant_id, project

    async def all(self) -> list[AppEnvVar]:
        rows = await self.session.scalars(
            select(AppEnvVar)
            .where(AppEnvVar.tenant_id == (self.tenant_id or ""), AppEnvVar.project == self.project)
            .order_by(AppEnvVar.key)
        )
        return list(rows.all())

    async def change(self, variables: list[NewValue], *, by: AdminUser) -> None:
        """Somebody saves these; the others stay. Only those that are different now count as a change."""
        changed = [
            v.key for v in variables
            if await self.set(v.key, v.value, is_secret=v.is_secret, is_build_time=v.is_build_time)
        ]
        if changed:
            record(self.session, by, "app.variables.set", self.project, ", ".join(changed))

    async def set(
        self, key: str, value: str, *, is_secret: bool = False, is_build_time: bool = False
    ) -> bool:
        """Add it, or change the one with this name; whether that made a difference. It may name another
        service's value, which has to exist."""
        existing = await self._one(key)
        try:
            await ServiceReferences(self.session).check(self.tenant_id, self.project, value)
        except ServiceReferenceError as exc:
            raise DockerEngineError(message=exc.message, code=422) from exc
        if existing is None:
            existing = AppEnvVar(tenant_id=self.tenant_id or "", project=self.project, key=key)
            self.session.add(existing)
        elif (
            can_read(existing.value) and decrypt(existing.value) == value
            and (existing.is_secret, existing.is_build_time) == (is_secret, is_build_time)
        ):
            return False
        existing.value = encrypt(value)
        existing.is_secret, existing.is_build_time = is_secret, is_build_time
        return True

    async def delete(self, key: str, *, by: AdminUser) -> bool:
        existing = await self._one(key)
        if existing is None:
            return False
        await self.session.delete(existing)
        record(self.session, by, "app.variables.remove", self.project, key)
        return True

    async def filled_in(self) -> dict[str, str]:
        """Their values as the app gets them: ``${{shop-db.url}}`` is what that service has now. One
        that doesn't resolve fails the deployment."""
        rows = await self.all()
        if lost := [row.key for row in rows if not can_read(row.value)]:
            raise VariablesProblem(
                message=f"The panel can't read the variable {lost[0]} any more. Enter it again, then deploy."
                if len(lost) == 1 else
                f"The panel can't read these variables any more: {', '.join(lost)}. Enter them again, then deploy.",
                code=422,
            )
        env = {row.key: decrypt(row.value) for row in rows}
        try:
            return await ServiceReferences(self.session).resolve(self.tenant_id, self.project, env)
        except ServiceReferenceError as exc:
            raise VariablesProblem(message=exc.message, code=422) from exc

    async def unreadable(self) -> list[str]:
        """The names of those to enter again: the panel can't read them, or they name a service that
        isn't there. A deployment would fail."""
        names = []
        for row in await self.all():
            try:
                await ServiceReferences(self.session).resolve(
                    self.tenant_id, self.project, {row.key: decrypt(row.value)}
                )
            except ServiceReferenceError:
                names.append(row.key)
            else:
                names += [] if can_read(row.value) else [row.key]
        return names

    async def for_build(self, env: dict[str, str]) -> tuple[dict[str, str], list[str]]:
        """Those of ``env`` that are marked for the build, and the names of the marked ones that it
        doesn't get: what a build is given can be read in the image afterwards."""
        marked = [row for row in await self.all() if row.is_build_time and row.key in env]
        left_out = [
            row.key for row in marked
            if row.is_secret or find_references(decrypt(row.value))
            or row.key in _NOT_FOR_BUILDS or not _NAME.fullmatch(row.key)
        ]
        return {row.key: env[row.key] for row in marked if row.key not in left_out}, left_out

    async def _one(self, key: str) -> AppEnvVar | None:
        return await self.session.scalar(
            select(AppEnvVar).where(
                AppEnvVar.tenant_id == (self.tenant_id or ""),
                AppEnvVar.project == self.project,
                AppEnvVar.key == key,
            )
        )
