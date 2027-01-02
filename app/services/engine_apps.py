"""Resolve an engine app (a Tetra Engine stack) for what is known about it.

Every engine app — git deploy, marketplace install or import — is a ``TenantResource``
(provider ``docker``, type ``app``) keyed by its compose project name. Analytics and
errors (GlitchTip) need the same two things from it: a tenant check and a public domain.
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Deployment, Domain, TenantResource
from app.models.domain import DOMAIN_VERIFIED
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.services.refusals import Refused
from app.services.stack_names import stack_owner
from app.services.tenant_resources import TenantResourceFilter


class EngineAppNotFound(Refused):
    """There is no such app, or it is another team's. Nobody learns which."""

    def __init__(self) -> None:
        super().__init__("App not found.", 404)


@dataclass(frozen=True)
class EngineAppRef:
    project: str
    name: str
    domain: str
    tenant_id: str


async def resolve_engine_app(
    session: AsyncSession, tenant_id: str | None, project: str
) -> EngineAppRef:
    access = TenantResourceFilter(session, tenant_id)
    allowed = await access.is_resource_accessible(
        provider=PROVIDER_DOCKER, resource_type=RESOURCE_TYPE_APP, external_id=project
    )
    if not allowed:
        raise EngineAppNotFound
    # Platform scope may look at any tenant's app; everyone else only at their own.
    platform = await access.is_platform()
    resource_q = select(TenantResource).where(
        TenantResource.provider == PROVIDER_DOCKER,
        TenantResource.resource_type == RESOURCE_TYPE_APP,
        TenantResource.external_id == project,
    )
    deploy_q = (
        select(Deployment.domain)
        .where(Deployment.project == project, Deployment.domain != "")
        .order_by(Deployment.created_at.desc())
        .limit(1)
    )
    if not platform:
        resource_q = resource_q.where(TenantResource.tenant_id == (tenant_id or ""))
        deploy_q = deploy_q.where(Deployment.tenant_id == (tenant_id or ""))
    resource = (await session.scalars(resource_q.limit(1))).first()
    if resource is None:
        raise EngineAppNotFound
    domain = await session.scalar(deploy_q) or ""
    if not domain and get_settings().apps_base_domain:
        domain = f"{project}.{get_settings().apps_base_domain}"
    return EngineAppRef(
        project=project, name=resource.display_name or project, domain=domain,
        tenant_id=resource.tenant_id,
    )


async def stack_at(session: AsyncSession, host: str) -> tuple[str, str] | None:
    """The team and the stack that open at an address, its own domain or the one from the panel, a
    preview too. None when there is none."""
    own = (
        await session.execute(
            select(Domain.tenant_id, Domain.project).where(
                Domain.hostname == host, Domain.status == DOMAIN_VERIFIED
            )
        )
    ).first()
    if own:
        return own.tenant_id, own.project
    project = host.removesuffix(f".{get_settings().apps_base_domain}")
    if project == host or (tenant_id := await stack_owner(session, project)) is None:
        return None
    return tenant_id, project


async def app_at(session: AsyncSession, host: str) -> EngineAppRef | None:
    """The app that opens at an address. None for a preview, or when there is none."""
    found = await stack_at(session, host)
    if found is None:
        return None
    tenant_id, project = found
    try:
        return await resolve_engine_app(session, tenant_id, project)
    except EngineAppNotFound:
        return None
