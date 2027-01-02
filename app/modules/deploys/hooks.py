"""Which repository deploys which app when somebody pushes to it."""

from secrets import token_hex

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, DeployHook
from app.modules.deploys.app_settings import require_git_address
from app.services.app_origin import refuse_other_origins
from app.services.audit import record
from app.services.code_hosts import host_of
from app.services.docker_engine import sanitize_project_name
from app.services.placement import refuse_another_teams
from app.services.refusals import Refused
from app.services.secrets import encrypt

# It would be deployed twice, or from a repository that isn't its own.
FROM_A_HOST = "This app is connected to its repository, so it needs no webhook. Change that in its Git settings."


class DeployHooks:
    def __init__(self, session: AsyncSession, tenant_id: str | None) -> None:
        self.session, self.tenant_id = session, tenant_id or ""

    async def create(
        self, project: str, *, git_url: str, ref: str = "main", port: int = 3000, previews: bool = True,
        by: AdminUser | None = None,
    ) -> tuple[DeployHook, str]:
        """The hook, and its secret for GitHub, which is shown only now."""
        require_git_address(git_url)
        project = sanitize_project_name(project)  # as its app is called on the server
        await refuse_other_origins(self.session, self.tenant_id, project)
        await refuse_another_teams(self.session, self.tenant_id, project)
        if await host_of(self.session, self.tenant_id, project):
            raise Refused(FROM_A_HOST, 409)
        secret = token_hex(20)
        hook = DeployHook(
            tenant_id=self.tenant_id, project=project, git_url=git_url, ref=ref, port=port,
            secret=encrypt(secret), enabled=True, previews=previews,
        )
        self.session.add(hook)
        if by is not None:
            record(self.session, by, "deploy_hook.create", project, ref)
        await self.session.flush()
        return hook, secret

    async def all(self) -> list[DeployHook]:
        rows = await self.session.scalars(
            select(DeployHook)
            .where(DeployHook.tenant_id == self.tenant_id)
            .order_by(DeployHook.created_at.desc())
        )
        return list(rows.all())

    async def delete(self, hook_id: str, *, by: AdminUser) -> bool:
        hook = await self.session.get(DeployHook, hook_id)
        if hook is None or hook.tenant_id != self.tenant_id:
            return False
        await self.session.delete(hook)
        record(self.session, by, "deploy_hook.delete", hook.project, hook.ref)
        return True
