"""The true state of an own address.

An address opens its app only when all of it is right: it was proven to belong to the team, DNS
leads it here, there is a certificate, and the router runs and knows it. What can't be checked is
``None`` or ``unknown``, never assumed. The panel looks at DNS and at its own server, and never opens
the address itself: with a name that leads to an internal service, somebody could use it to look
around in the server's network.
"""

import asyncio
from dataclasses import dataclass
from ipaddress import ip_address, ip_network
from typing import Literal

from app.config import get_settings
from app.models import Domain
from app.models.domain import DOMAIN_VERIFIED
from app.modules.domains.dns_lookup import DnsSilent, Resolver
from app.services.docker_engine import DockerEngine, DockerEngineError, EdgeContainer
from app.services.edge import app_hostname
from app.services.edge_status import edge_status
from app.services.http import ProviderAPIError
from app.services.stack_names import routes_stack

State = Literal["waiting", "connecting", "live"]
Certificate = Literal["active", "waiting", "none", "unknown"]
# Where DNS says that an address leads. "hidden" behind Cloudflare's proxy.
Leads = Literal["here", "elsewhere", "hidden", "silent"]

# Seconds for Cloudflare to answer about one address, so that a page with many still opens.
_PATIENCE = 5.0

# https://www.cloudflare.com/ips. Behind these a CNAME can't be seen.
_CLOUDFLARE = [
    ip_network(block)
    for block in (
        "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22",
        "141.101.64.0/18", "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20",
        "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
        "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
        "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32",
        "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32",
    )
]


@dataclass(frozen=True, slots=True)
class Server:
    """What this server does for visitors. ``None`` where Docker can't be asked."""

    routing: bool | None
    # Every container that the router reads, stopped ones too.
    containers: tuple[EdgeContainer, ...] | None


@dataclass(frozen=True, slots=True)
class AddressState:
    state: State
    points_here: bool | None
    certificate: Certificate
    # One sentence on what is missing. Empty when nothing is.
    reason: str


def cname_target(project: str) -> str:
    """Where an own address has to lead. With Cloudflare for SaaS (ADR 0009) that is its entry,
    which makes the certificates. Otherwise the app's address from the panel."""
    return get_settings().cloudflare_saas_cname_target or app_hostname(project)


async def look_at_server(engine: DockerEngine) -> Server:
    status = await edge_status(engine)
    if status.works is None:
        return Server(None, None)
    try:
        return Server(status.works, tuple(await engine.edge_containers()))
    except DockerEngineError:
        return Server(status.works, None)


async def state_of(domain: Domain, *, resolver: Resolver, cf, edge: Server) -> AddressState:
    """``cf`` is a ``CloudflareClient``."""
    target = cname_target(domain.project)
    (certificate, confirmed), leads = await asyncio.gather(
        _certificate(domain, cf), _where(domain.hostname, target, resolver)
    )
    if leads == "hidden":
        leads = "here" if confirmed else await _in_our_zone(domain.hostname, target, resolver, cf)
    reason = _missing(domain, leads, certificate, edge)
    points_here = {"here": True, "elsewhere": False}.get(leads)
    state: State = "connecting" if reason else "live"
    if domain.status != DOMAIN_VERIFIED:
        state = "waiting"
    return AddressState(state, points_here, certificate, reason)


def _missing(domain: Domain, leads: Leads, certificate: Certificate, edge: Server) -> str:
    if domain.status != DOMAIN_VERIFIED:
        return "Add the TXT record that proves this address is yours, then check again."
    if leads == "elsewhere":
        return "This address doesn't lead here yet. Add the CNAME record, then check again."
    if edge.containers is not None and (reason := _not_connected(domain, edge.containers)):
        return reason
    if certificate == "waiting":
        if not domain.cf_hostname_id:
            return "The certificate couldn't be requested. Check again to retry."
        return "The certificate is being made. This can take a few minutes."
    if certificate == "unknown":
        return "Cloudflare doesn't answer, so nobody knows whether the certificate is ready."
    if edge.routing is False:
        return "Visitors can't reach apps on this server right now."
    if leads == "hidden":
        return "This address goes through Cloudflare, which hides where it leads."
    if leads == "silent":
        return "DNS doesn't answer, so nobody knows where this address leads."
    if edge.routing is None or edge.containers is None:
        return "The server doesn't answer, so nobody knows whether visitors get through."
    return ""


def _not_connected(domain: Domain, containers: tuple[EdgeContainer, ...]) -> str:
    app = [c for c in containers if c.stack == domain.project]
    if not app:
        return "Deploy the app once more."
    if not any(c.running for c in app):
        return "The app is stopped."
    naming = [c for c in containers if domain.hostname in c.addresses]
    own = (domain.project, routes_stack(domain.project))
    if any(c.running and c.stack in own for c in naming):
        return ""
    if any(c.stack not in own for c in naming):
        return "Another app on this server still has this address, until that app's next deployment."
    return "The address isn't connected to the app yet. Check again to retry."


async def _certificate(domain: Domain, cf) -> tuple[Certificate, bool]:
    """Also whether Cloudflare itself confirms that visitors of the address come to it."""
    zone_id = get_settings().cloudflare_saas_zone_id
    if not zone_id or not cf.is_configured():
        return "none", False
    if not domain.cf_hostname_id:
        return "waiting", False
    try:
        async with asyncio.timeout(_PATIENCE):
            found = await cf.get_custom_hostname(zone_id, domain.cf_hostname_id)
    except (ProviderAPIError, TimeoutError):
        return "unknown", False
    ready = (found.get("ssl") or {}).get("status") == "active"
    return ("active" if ready else "waiting"), found.get("status") == "active"


async def _where(hostname: str, target: str, resolver: Resolver) -> Leads:
    """Asked for an address, DNS also names every CNAME on the way to it. At the top of a domain
    there is none, only the same addresses."""
    proxied = False
    try:
        for kind in ("A", "AAAA"):
            answers = [line.rstrip(".").lower() for line in await resolver(kind, hostname)]
            if target in answers:
                return "here"
            own = _addresses(answers)
            if own and own & _addresses(await resolver(kind, target)):
                return "here"
            proxied = proxied or _behind_cloudflare(own)
    except DnsSilent:
        return "silent"
    return "hidden" if proxied else "elsewhere"


async def _in_our_zone(hostname: str, target: str, resolver: Resolver, cf) -> Leads:
    """Behind Cloudflare's proxy DNS doesn't show the record. If the panel keeps the domain's DNS
    itself, the record can be read there."""
    try:
        async with asyncio.timeout(_PATIENCE):
            zones = [z for z in await cf.list_zones() if f".{hostname}".endswith(f".{z.name}")]
            if not zones:
                return "hidden"
            records = await cf.list_dns_records(max(zones, key=lambda z: len(z.name)).id)
            for name in (hostname, f"*.{hostname.partition('.')[2]}"):
                found = [r for r in records if r.name == name and r.type in ("A", "AAAA", "CNAME")]
                if found:
                    break
            else:
                return "hidden"
            for record in found:
                if record.type == "CNAME":
                    content = record.content.rstrip(".").lower()
                    return "here" if content == target else await _where(content, target, resolver)
                wanted = _addresses(await resolver(record.type, target))
                if _addresses([record.content]) & wanted:
                    return "here"
                if _behind_cloudflare(wanted):
                    return "hidden"
            return "elsewhere"
    except (ProviderAPIError, DnsSilent, TimeoutError):
        return "hidden"


def _behind_cloudflare(addresses: set) -> bool:
    return any(address in block for address in addresses for block in _CLOUDFLARE)


def _addresses(lines: list[str]) -> set:
    found = set()
    for line in lines:
        try:
            found.add(ip_address(line))
        except ValueError:  # A CNAME on the way.
            continue
    return found
