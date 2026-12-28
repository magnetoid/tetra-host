"""`/api/v1/dns`: a team's zones at Cloudflare and their records. What a project shows of them is in
``project_api.py``."""

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import ActionResponse, ProviderSummary, provider_summary
from app.api.deps import get_current_api_admin, require_team_manager
from app.db import DB_SESSION
from app.models import AdminUser
from app.modules.dns.schemas import (
    CachePurgeRequest,
    DnsExportResponse,
    DnsImportRequest,
    DNSRecordCreateRequest,
    DNSRecordSummary,
    DNSRecordUpdateRequest,
    DNSRecordUse,
    DNSResponse,
    DnssecUpdateRequest,
    DNSZoneSummary,
    ZoneAnalytics,
    ZoneAnalyticsPoint,
    ZoneAnalyticsTotals,
    ZoneSettings,
    ZoneSettingUpdateRequest,
)
from app.modules.dns.service import DnsService
from app.modules.dns.uses import RecordUses
from app.services.cloudflare import count_bind_records
from app.services.http import ProviderAPIError

router = APIRouter(prefix="/api/v1", tags=["api"])


@router.get("/dns", response_model=DNSResponse)
async def api_dns(
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> DNSResponse:
    service = DnsService(request)
    zone_id = request.query_params.get("zone")
    providers: list[ProviderSummary] = []
    zones = []
    records = []
    selected_zone = ""
    try:
        zones, records, selected_zone = await service.load_for_tenant(
            session,
            current_admin.tenant_id,
            zone_id=zone_id,
            refresh=request.query_params.get("refresh") == "1",
        )
        detail = "Token missing"
        if service.client.is_configured():
            detail = f"{len(zones)} DNS zones"
        providers.append(provider_summary("Cloudflare", service.client.is_configured(), detail))
    except ProviderAPIError as exc:
        providers.append(ProviderSummary(name="Cloudflare", status="degraded", detail=str(exc)))

    selected_zone = selected_zone or (zones[0].id if zones else "")
    uses = await RecordUses(request, session, current_admin.tenant_id).of(records) if records else {}
    return DNSResponse(
        providers=providers,
        selected_zone=selected_zone,
        zones=[DNSZoneSummary(**zone.model_dump()) for zone in zones],
        records=[
            DNSRecordSummary(
                **record.model_dump(),
                use=DNSRecordUse(**asdict(uses[record.id])) if record.id in uses else None,
            )
            for record in records
        ],
    )


@router.post("/dns/zones/{zone_id}/records", response_model=ActionResponse)
async def api_create_dns_record(
    zone_id: str,
    payload: DNSRecordCreateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> ActionResponse:
    service = DnsService(request)
    try:
        await service.create_record_for_tenant(
            session,
            current_admin.tenant_id,
            zone_id,
            record_type=payload.type,
            name=payload.name,
            content=payload.content,
            ttl=payload.ttl,
            proxied=payload.proxied,
            priority=payload.priority,
        )
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    await service.note(session, current_admin, "dns.record_add", zone_id, f"{payload.type} {payload.name}")
    return ActionResponse(message="DNS record created.")


@router.put(
    "/dns/zones/{zone_id}/records/{record_id}", response_model=ActionResponse
)
async def api_update_dns_record(
    zone_id: str,
    record_id: str,
    payload: DNSRecordUpdateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> ActionResponse:
    service = DnsService(request)
    try:
        await service.update_record_for_tenant(
            session,
            current_admin.tenant_id,
            zone_id,
            record_id,
            record_type=payload.type,
            name=payload.name,
            content=payload.content,
            ttl=payload.ttl,
            proxied=payload.proxied,
            priority=payload.priority,
            was=payload.was.model_dump() if payload.was else None,
        )
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    await service.note(session, current_admin, "dns.record_change", zone_id, f"{payload.type} {payload.name}")
    return ActionResponse(message="DNS record updated.")


@router.delete(
    "/dns/zones/{zone_id}/records/{record_id}", response_model=ActionResponse
)
async def api_delete_dns_record(
    zone_id: str,
    record_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> ActionResponse:
    service = DnsService(request)
    try:
        label = await service.label_of(session, current_admin.tenant_id, zone_id, record_id)
        await service.delete_record_for_tenant(session, current_admin.tenant_id, zone_id, record_id)
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    await service.note(session, current_admin, "dns.record_delete", zone_id, label)
    return ActionResponse(message="DNS record deleted.")


@router.get("/dns/zones/{zone_id}/settings", response_model=ZoneSettings)
async def api_zone_settings(
    zone_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ZoneSettings:
    service = DnsService(request)
    try:
        settings = await service.get_zone_settings_for_tenant(session, current_admin.tenant_id, zone_id)
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return ZoneSettings(
        ssl=str(settings.get("ssl", "")),
        always_use_https=str(settings.get("always_use_https", "")),
        development_mode=str(settings.get("development_mode", "")),
        security_level=str(settings.get("security_level", "")),
        dnssec=str(settings.get("dnssec", "")),
    )


@router.patch("/dns/zones/{zone_id}/settings", response_model=ActionResponse)
async def api_update_zone_setting(
    zone_id: str,
    payload: ZoneSettingUpdateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> ActionResponse:
    service = DnsService(request)
    try:
        await service.update_zone_setting_for_tenant(
            session, current_admin.tenant_id, zone_id, payload.setting, payload.value
        )
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    await service.note(session, current_admin, "dns.setting", zone_id, f"{payload.setting}: {payload.value}")
    return ActionResponse(message=f"{payload.setting} updated.")


@router.patch("/dns/zones/{zone_id}/dnssec", response_model=ActionResponse)
async def api_update_dnssec(
    zone_id: str,
    payload: DnssecUpdateRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> ActionResponse:
    service = DnsService(request)
    try:
        await service.update_dnssec_for_tenant(session, current_admin.tenant_id, zone_id, payload.status)
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    await service.note(session, current_admin, "dns.dnssec", zone_id, payload.status)
    return ActionResponse(message="DNSSEC updated.")


@router.post("/dns/zones/{zone_id}/purge", response_model=ActionResponse)
async def api_purge_cache(
    zone_id: str,
    payload: CachePurgeRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> ActionResponse:
    service = DnsService(request)
    try:
        await service.purge_cache_for_tenant(
            session, current_admin.tenant_id, zone_id, everything=payload.everything, files=payload.files
        )
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    purged = "everything" if payload.everything or not payload.files else f"{len(payload.files)} files"
    await service.note(session, current_admin, "dns.purge", zone_id, purged)
    return ActionResponse(message="Cache purge requested.")


@router.get("/dns/zones/{zone_id}/analytics", response_model=ZoneAnalytics)
async def api_zone_analytics(
    zone_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> ZoneAnalytics:
    service = DnsService(request)
    try:
        days = int(request.query_params.get("days", "7"))
    except ValueError:
        days = 7
    try:
        data = await service.get_zone_analytics_for_tenant(
            session, current_admin.tenant_id, zone_id, days=days
        )
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return ZoneAnalytics(
        zone_id=zone_id,
        since=str(data.get("since", "")),
        until=str(data.get("until", "")),
        points=[ZoneAnalyticsPoint(**point) for point in data.get("points", [])],
        totals=ZoneAnalyticsTotals(**data.get("totals", {})),
    )


@router.get("/dns/zones/{zone_id}/export", response_model=DnsExportResponse)
async def api_export_dns_records(
    zone_id: str,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> DnsExportResponse:
    service = DnsService(request)
    try:
        bind = await service.export_records_for_tenant(session, current_admin.tenant_id, zone_id)
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    return DnsExportResponse(zone_id=zone_id, bind=bind, record_count=count_bind_records(bind))


@router.post("/dns/zones/{zone_id}/import", response_model=ActionResponse)
async def api_import_dns_records(
    zone_id: str,
    payload: DnsImportRequest,
    request: Request,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_team_manager),
) -> ActionResponse:
    service = DnsService(request)
    if not payload.bind.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No zone file provided.")
    try:
        result = await service.import_records_for_tenant(
            session, current_admin.tenant_id, zone_id, payload.bind
        )
    except ProviderAPIError as exc:
        status_code = exc.status_code or status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc
    await service.note(
        session, current_admin, "dns.import", zone_id, f"{count_bind_records(payload.bind)} records"
    )
    recs_added = ((result.get("result") or {}).get("recs_added")) if isinstance(result, dict) else None
    message = f"Imported {recs_added} records." if recs_added is not None else "DNS records imported."
    return ActionResponse(message=message)
