"""Writing down what somebody can reach: when an owner chooses it, and when they join."""

import json
from collections.abc import Sequence

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AdminUser,
    DeployHook,
    NotificationChannel,
    ProjectAccess,
    TenantInvite,
    WorkspaceProject,
)
from app.models.admin import REACH_ALL, REACH_CHOSEN
from app.models.reach import PROJECT_LOOK, PROJECT_NONE
from app.models.team import ROLE_MEMBER


def read_kept(kept: str) -> dict:
    """Of an invitation."""
    if not kept:
        return {"everything": True, "looks_after_mail": False, "projects": []}
    return json.loads(kept)


async def set_reach(
    session: AsyncSession, person: AdminUser, *, everything: bool,
    looks_after_mail: bool = False, projects: Sequence[tuple[str, bool, bool]] = (),
) -> None:
    """Instead of what they had. ``projects``: each one's id, whether they look at it, and its mail."""
    person.reach = REACH_ALL if everything else REACH_CHOSEN
    person.looks_after_mail = everything and looks_after_mail
    await session.flush()
    await session.execute(delete(ProjectAccess).where(ProjectAccess.person_id == person.id))
    session.add_all(
        ProjectAccess(
            tenant_id=person.tenant_id, person_id=person.id, project_id=project_id,
            project=PROJECT_LOOK if look else PROJECT_NONE, mail=mail,
        )
        for project_id, look, mail in projects
    )
    await session.flush()


async def stop_pushes_of(session: AsyncSession, person: AdminUser) -> list[str]:
    """Switches off the deploys on push that they set up, as they know the secret. Gives the apps."""
    theirs = (DeployHook.tenant_id == person.tenant_id, DeployHook.created_by == person.id, DeployHook.enabled.is_(True))
    apps = await session.scalars(select(DeployHook.project).where(*theirs))
    stopped = sorted(set(apps.all()))
    await session.execute(
        update(DeployHook).where(*theirs).values(enabled=False).execution_options(synchronize_session=False)
    )
    return stopped


async def stop_notices_of(session: AsyncSession, person: AdminUser) -> list[NotificationChannel]:
    """Switches off the notices that they set up, which tell of every project."""
    found = (await session.scalars(select(NotificationChannel).where(
        NotificationChannel.tenant_id == person.tenant_id, NotificationChannel.created_by == person.id,
        NotificationChannel.enabled.is_(True),
    ))).all()
    for channel in found:
        channel.enabled = False
    return list(found)


async def limits_somebody_with_a_password(session: AsyncSession, tenant_id: str) -> bool:
    """Who signs in by the team's provider alone has one address there and here. Also somebody removed since."""
    return await session.scalar(
        select(AdminUser.id).where(AdminUser.tenant_id == tenant_id, AdminUser.reach != REACH_ALL, AdminUser.has_password).limit(1)
    ) is not None


async def set_as_invited(session: AsyncSession, person: AdminUser, invite: TenantInvite) -> None:
    """Also for somebody who comes back: nothing is left of what they had."""
    kept = read_kept(invite.reach if invite.role == ROLE_MEMBER else "")
    ids = [pid for pid, _, _ in kept["projects"]]
    there = set((await session.scalars(
        select(WorkspaceProject.id).where(WorkspaceProject.tenant_id == invite.tenant_id, WorkspaceProject.id.in_(ids))
    )).all()) if ids else set()
    await set_reach(
        session, person, everything=kept["everything"], looks_after_mail=kept["looks_after_mail"],
        projects=[(pid, look, mail) for pid, look, mail in kept["projects"] if pid in there],
    )
    if not kept["everything"]:
        await stop_pushes_of(session, person)
        await stop_notices_of(session, person)
