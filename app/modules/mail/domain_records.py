"""The DNS records that a mail domain needs: what is there now, and adding what is missing."""

from typing import Any

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.modules.dns.service import DnsService
from app.modules.domains import dns_lookup
from app.modules.mail.records import compare
from app.services.cloudflare import CloudflareDNSRecord
from app.services.http import ProviderAPIError
from app.services.mailcow import MailcowClient

UNREADABLE = (
    "The DNS records of this domain couldn't be read, so nothing was added. "
    "Try again in a few minutes."
)
DIFFERENT = "A different record is there. Change it where you keep this domain's DNS."
MAIL_ELSEWHERE = "This domain's mail goes to another server, so this wasn't added."


def _at(in_zone: list[CloudflareDNSRecord], rtype: str, name: str) -> list[str]:
    """What the zone has at this name, of this type."""
    return [
        r.content for r in in_zone if r.type == rtype and r.name.rstrip(".").lower() == name.lower()
    ]


def to_leave(checks: list[dict[str, Any]]) -> dict[tuple[str, str], str]:
    """The records not to add, by (type, name), and why. A second SPF or DMARC would break
    both. While mail goes to another server, our SPF and DMARC would have the mail that is
    sent from there taken for spam; DKIM only adds a key."""
    elsewhere = any(c["type"] == "MX" and c["state"] == "different" for c in checks)
    leave = {}
    for c in checks:
        if c["state"] != "missing":
            leave[c["type"], c["name"]] = "Already there." if c["state"] == "ok" else DIFFERENT
        elif elsewhere and not c["wanted"].lower().startswith("v=dkim1"):
            leave[c["type"], c["name"]] = MAIL_ELSEWHERE
    return leave


class DomainRecords:
    def __init__(self, request: Request, client: MailcowClient) -> None:
        self.request, self.client = request, client
        settings = get_settings()
        self.mail_hostname = settings.mail_hostname
        self.spf_record = settings.mail_spf_record
        self.dmarc_record = settings.mail_dmarc_record

    async def dkim(self, domain: str) -> tuple[str, str]:
        dkim = await self.client.get_dkim(domain)
        txt = str(dkim.get("dkim_txt") or "")
        selector = str(dkim.get("dkim_selector") or "dkim")
        return (f"{selector}._domainkey.{domain}" if txt else ""), txt

    async def checks(
        self, session: AsyncSession, tenant_id: str | None, domain: str, *, zone_only: bool = False
    ) -> list[dict[str, Any]]:
        """What the domain needs in DNS against what it has: read from the team's own zone
        when Cloudflare keeps it, else from public DNS. With ``zone_only`` the zone must be
        read, or it raises 409 UNREADABLE: public DNS can't say what is in the zone."""
        dkim_name, dkim_txt = await self.dkim(domain)
        planned = self._planned(domain, dkim_name=dkim_name, dkim_txt=dkim_txt)
        in_zone: list[CloudflareDNSRecord] | None = None
        try:
            zone = await DnsService(self.request).teams_zone(session, tenant_id, domain)
            if zone is not None:
                in_zone = await DnsService(self.request).client.list_dns_records(
                    zone.id, refresh=zone_only
                )
        except ProviderAPIError:
            zone, in_zone = None, None
        if zone_only and in_zone is None:
            raise ProviderAPIError(service="Cloudflare", message=UNREADABLE, status_code=409)
        checks = []
        for rtype, name, wanted, _priority in planned:
            answers: list[str] | None
            if in_zone is not None:
                answers = _at(in_zone, rtype, name)
            else:
                try:
                    answers = await dns_lookup.look_up(rtype, name)
                except dns_lookup.DnsSilent:
                    answers = None
            checks.append(compare(rtype, name, wanted, answers))
        return checks

    def _planned(
        self, domain: str, *, dkim_name: str, dkim_txt: str
    ) -> list[tuple[str, str, str, int | None]]:
        planned: list[tuple[str, str, str, int | None]] = []
        if self.mail_hostname:
            planned.append(("MX", domain, self.mail_hostname, 10))
        planned.append(("TXT", domain, self.spf_record, None))
        if dkim_txt:
            planned.append(("TXT", dkim_name, dkim_txt, None))
        planned.append(("TXT", f"_dmarc.{domain}", self.dmarc_record, None))
        return planned

    async def add(
        self,
        session: AsyncSession,
        tenant_id: str | None,
        domain: str,
        *,
        dkim_name: str,
        dkim_txt: str,
        leave: dict[tuple[str, str], str] | None = None,
    ) -> tuple[str, list[dict[str, str]]]:
        """Create MX/SPF/DKIM/DMARC in the tenant's matching Cloudflare zone.

        ``leave`` names records not to create, by (type, name), with the reason reported.
        Without it the zone is read first; if it can't be, nothing is created.

        Entirely best-effort: every outcome is reported per record ("created" /
        "failed" / "skipped") and never fails the domain creation itself.
        """
        planned = self._planned(domain, dkim_name=dkim_name, dkim_txt=dkim_txt)

        def skipped(reason: str) -> tuple[str, list[dict[str, str]]]:
            return "", [
                {"name": name, "record_type": rtype, "status": "skipped", "detail": reason}
                for rtype, name, _content, _prio in planned
            ]

        dns = DnsService(self.request)
        if not dns.client.is_configured():
            return skipped("Cloudflare is not configured.")
        try:
            zone = await DnsService(self.request).teams_zone(session, tenant_id, domain)
        except ProviderAPIError as exc:
            return skipped(f"Could not list zones: {exc}")
        if zone is None:
            return skipped("No matching Cloudflare zone.")
        if leave is None:
            try:
                in_zone = await dns.client.list_dns_records(zone.id, refresh=True)
            except ProviderAPIError:
                return skipped(UNREADABLE)
            leave = to_leave([
                compare(rtype, name, content, _at(in_zone, rtype, name))
                for rtype, name, content, _prio in planned
            ])

        report: list[dict[str, str]] = []
        for rtype, name, content, priority in planned:
            if (rtype, name) in leave:
                report.append(
                    {"name": name, "record_type": rtype, "status": "skipped",
                     "detail": leave[(rtype, name)]}
                )
                continue
            try:
                await dns.create_record_for_tenant(
                    session, tenant_id, zone.id,
                    record_type=rtype, name=name, content=content, priority=priority,
                )
                report.append(
                    {"name": name, "record_type": rtype, "status": "created", "detail": ""}
                )
            except ProviderAPIError as exc:
                report.append(
                    {"name": name, "record_type": rtype, "status": "failed", "detail": str(exc)}
                )
        return zone.name, report
