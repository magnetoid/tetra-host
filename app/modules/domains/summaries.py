"""Own addresses as `/api/v1` shows them, each with its true state."""

import asyncio
from dataclasses import replace

from fastapi import Request

from app.config import get_settings
from app.db import session_scope
from app.models import Domain
from app.modules.domains import dns_lookup
from app.modules.domains.schemas import DomainSummary
from app.modules.domains.service import DomainsService
from app.modules.domains.state import look_at_server, state_of
from app.services.cloudflare import CloudflareClient
from app.services.docker_engine import DockerEngine
from app.services.stack_names import routes_stack, stack_owners

# Each takes a few questions to DNS and Cloudflare, and nobody waits for a page longer than 30 s.
_AT_ONCE = 16


async def domain_summaries(request: Request, domains: list[Domain]) -> list[DomainSummary]:
    if not domains:
        return []
    cf = CloudflareClient.from_settings(
        http_client=request.app.state.http_client, cache=request.app.state.cache
    )
    server = await look_at_server(DockerEngine(docker_bin=get_settings().docker_bin))
    async with session_scope() as session:
        owners = await stack_owners(session)
    limit = asyncio.Semaphore(_AT_ONCE)

    async def one(domain: Domain) -> DomainSummary:
        edge = server
        if edge.containers and owners.get(domain.project, domain.tenant_id) != domain.tenant_id:
            # Its app never went live, and how the one of another team is is nobody's business here.
            theirs = (domain.project, routes_stack(domain.project))
            edge = replace(edge, containers=tuple(c for c in edge.containers if c.stack not in theirs))
        async with limit:
            seen = await state_of(domain, resolver=dns_lookup.look_up, cf=cf, edge=edge)
        return DomainSummary(
            id=domain.id, project=domain.project, hostname=domain.hostname, status=domain.status,
            **DomainsService.instructions(domain),
            state=seen.state, points_here=seen.points_here, certificate=seen.certificate,
            reason=seen.reason,
        )

    return list(await asyncio.gather(*(one(domain) for domain in domains)))


async def domain_summary(request: Request, domain: Domain) -> DomainSummary:
    return (await domain_summaries(request, [domain]))[0]
