"""What Cloudflare counted for the domains of an app. It also sees what it answered by itself, which
never comes to this server. It counts per domain, so other apps on the same domain are in it too."""

import asyncio

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.service import PERIOD_DAYS, USUAL_PERIOD
from app.modules.console.view import Out
from app.modules.dns.service import DnsService
from app.modules.domains.verified import verified_hostnames
from app.services.cloudflare import CloudflareZone
from app.services.engine_apps import resolve_engine_app
from app.services.http import ProviderAPIError

SILENT = "Cloudflare doesn't answer right now."


class CloudflareDay(Out):
    date: str
    requests: int
    cached: int


class CloudflareDomain(Out):
    """``since`` is the first day in it: Cloudflare counts whole days. ``visitors_a_day`` is an
    average, because the same visitor counts again each day. ``cached`` is what Cloudflare answered
    without this server."""

    domain: str
    since: str
    requests: int
    cached: int
    bytes: int
    threats: int
    visitors_a_day: int
    days: list[CloudflareDay]


class AtCloudflare(Out):
    """No ``domains`` and no ``note``: none of the app's domains is in the team's Cloudflare."""

    note: str = ""
    domains: list[CloudflareDomain] = []


async def at_cloudflare(
    request: Request, session: AsyncSession, tenant_id: str | None, project: str, period: str
) -> AtCloudflare:
    """Raises ``EngineAppNotFound`` when the app isn't this team's."""
    app = await resolve_engine_app(session, tenant_id, project)
    dns = DnsService(request)
    zones: dict[str, CloudflareZone] = {}
    try:
        for hostname in await verified_hostnames(session, app.tenant_id, project):
            if zone := await dns.teams_zone(session, app.tenant_id, hostname):
                zones[zone.id] = zone
        # Of a single day there is only what happened since midnight, so yesterday comes with it.
        days = max(2, PERIOD_DAYS.get(period, PERIOD_DAYS[USUAL_PERIOD]))
        answers = await asyncio.gather(*(dns.client.get_zone_analytics(i, days=days) for i in zones))
    except ProviderAPIError:
        return AtCloudflare(note=SILENT)
    return AtCloudflare(
        domains=[_domain(zone.name, data) for zone, data in zip(zones.values(), answers, strict=True)]
    )


def _domain(name: str, data: dict) -> CloudflareDomain:
    totals, points = data["totals"], data["points"]
    return CloudflareDomain(
        domain=name, since=data["since"], requests=totals.get("requests", 0),
        cached=totals.get("cached_requests", 0), bytes=totals.get("bytes", 0),
        threats=totals.get("threats", 0),
        visitors_a_day=round(totals.get("uniques", 0) / len(points)) if points else 0,
        days=[
            CloudflareDay(date=p["date"], requests=p["requests"], cached=p["cached_requests"])
            for p in points
        ],
    )
