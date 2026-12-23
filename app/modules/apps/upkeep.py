"""What the panel sets right about installed templates when it starts."""

import logging

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import Deployment, TenantResource
from app.models.deployment import BUILDER_TEMPLATE
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.services.app_catalog import AppCatalog, services_that_stay_up
from app.services.docker_engine import DockerEngine

logger = logging.getLogger(__name__)


async def keep_installed_templates_up() -> None:
    """Until 2026-12-23 templates were installed without a restart rule, so their apps stayed
    stopped after the server restarted. Those that run get one; a second time changes nothing."""
    settings = get_settings()
    if not settings.enable_provider_actions:
        return
    async with session_scope() as session:
        installed = (
            await session.execute(
                select(Deployment.project, Deployment.image)
                .join(
                    TenantResource,
                    (TenantResource.tenant_id == Deployment.tenant_id)
                    & (TenantResource.external_id == Deployment.project),
                )
                .where(
                    Deployment.builder == BUILDER_TEMPLATE,
                    TenantResource.provider == PROVIDER_DOCKER,
                    TenantResource.resource_type == RESOURCE_TYPE_APP,
                )
            )
        ).all()
    catalog = AppCatalog()
    stacks: dict[str, set[str]] = {}
    for project, slug in installed:
        template = await catalog.get_template(slug)
        if template is not None:
            stacks[project] = services_that_stay_up(template.decoded_compose())
    if not stacks:
        return
    changed = await DockerEngine(docker_bin=settings.docker_bin).keep_up(stacks)
    if changed:
        logger.info("these start again after a restart now: %s", ", ".join(changed))
