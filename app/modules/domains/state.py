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
from app.services.docker_engine import DockerEngine, DockerEngineError
from app.services.edge import app_hostname
from app.services.edge_status import edge_status
from app.services.http import ProviderAPIError

State = Literal["waiting", "connecting", "live"]
Certificate = Literal["active", "waiting", "none", "unknown"]
# Where DNS says that an address leads. "hidden" behind the proxy of another Cloudflare account.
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
    # The addresses that the router knows, and the apps it can send visitors to.
    addresses: frozenset[str] | None
    apps: frozenset[str] | None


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
        return Server(None, None, None)
    try:
        containers = await engine.edge_containers()
    except DockerEngineError:
        return Server(status.works, None, None)
    return Server(
        status.works,
        frozenset(address for c in containers if c.running for address in c.addresses),
        frozenset(c.stack for c in containers),
    )


async def state_of(domain: Domain, *, resolver: Resolver, cf, edge: Server) -> AddressState:
    """``cf`` is a ``CloudflareClient``."""
    (certificate, confirmed), leads = await asyncio.gather(
        _certificate(domain, cf), _where(domain.hostname, cname_target(domain.project), resolver)
    )
    if leads == "hidden" and confirmed:
        leads = "here"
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
    if edge.addresses is not None and domain.hostname not in edge.addresses:
        if domain.project in (edge.apps or ()):
            return "The address isn't connected to the app yet. Check again to retry."
        return "Deploy the app once more."
    if certificate == "waiting":
        if not domain.cf_hostname_id:
            return "The certificate couldn't be requested. Check again to retry."
        return "The certificate is being made. This can take a few minutes."
    if certificate == "unknown":
        return "Cloudflare doesn't answer, so nobody knows whether the certificate is ready."
    if edge.routing is False:
        return "Visitors can't reach apps on this server right now."
    if leads == "hidden":
        return "This address goes through another Cloudflare account, which hides where it leads."
    if leads == "silent":
        return "DNS doesn't answer, so nobody knows where this address leads."
    if edge.routing is None or edge.addresses is None:
        return "The server doesn't answer, so nobody knows whether visitors get through."
    return ""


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
            proxied = proxied or any(address in block for address in own for block in _CLOUDFLARE)
    except DnsSilent:
        return "silent"
    return "hidden" if proxied else "elsewhere"


def _addresses(lines: list[str]) -> set:
    found = set()
    for line in lines:
        try:
            found.add(ip_address(line))
        except ValueError:  # A CNAME on the way.
            continue
    return found
