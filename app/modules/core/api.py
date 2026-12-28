"""`/api/v1/meta/capabilities`, `/plugins` and `/admin/plugins`: what the panel is built from; and
`/status`: whether it works, open to everybody.

The team is always the signed-in person's own, so no address names one. Only platform admins see
and change plugins, also those of their own team (ADR 0020).
"""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import (
    get_current_api_admin,
    get_plugin_state,
    require_platform_admin,
)
from app.models import AdminUser
from app.modules.core.schemas import StatusComponent, StatusResponse
from app.plugins import Item
from app.services.cloudflare import CloudflareClient
from app.services.docker_engine import DockerEngineError
from app.services.http import ProviderAPIError
from app.services.plugin_settings import (
    PluginSettingError,
    change_plugin_settings,
    plugin_settings,
)
from app.services.plugin_state import (
    PLATFORM,
    PluginStateService,
    PluginSwitchError,
    PluginView,
)

router = APIRouter(prefix="/api/v1", tags=["api"])


class PluginItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    label: str
    order: int
    description: str
    roles: list[str]
    for_git_apps: bool
    kind: str
    in_project: str


class PluginItemsOut(BaseModel):
    """What is added to the panel, by place."""

    model_config = ConfigDict(from_attributes=True)

    menu: list[PluginItemOut]
    project_tabs: list[PluginItemOut]
    overview_services: list[PluginItemOut]
    overview_cards: list[PluginItemOut]
    project_settings: list[PluginItemOut]
    app_tabs: list[PluginItemOut]
    app_settings: list[PluginItemOut]
    app_cards: list[PluginItemOut]
    domain_tabs: list[PluginItemOut]
    team_settings: list[PluginItemOut]
    admin_sections: list[PluginItemOut]
    account_sections: list[PluginItemOut]
    new_items: list[PluginItemOut]
    service_pages: list[PluginItemOut]


class PluginChoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    value: str
    label: str


class PluginSettingOut(BaseModel):
    """One setting of a plugin, without what the team set."""

    model_config = ConfigDict(from_attributes=True)

    key: str
    label: str
    default: str
    kind: Literal["choice", "number", "time", "addresses"]
    help: str
    choices: list[PluginChoiceOut]
    least: int
    most: int


class PluginOut(BaseModel):
    key: str
    version: str
    label: str
    description: str
    requires: list[str]
    audience: Literal["team", "platform_admin"]
    core: bool
    pauses: str
    contributes: PluginItemsOut
    settings: list[PluginSettingOut]
    enabled: bool
    # Off in the server's settings, so it can't be switched on in the panel.
    locked: bool


class PluginSwitchIn(BaseModel):
    enabled: bool
    # Other plugins the person agreed to switch off along with this one.
    together: list[str] = Field(default_factory=list, alias="with")


class CapabilitiesTeam(BaseModel):
    slug: str
    name: str
    # pending | active | suspended | rejected. Only an active team can change anything.
    status: str


class CapabilitiesPerson(BaseModel):
    name: str
    email: str
    role: str
    # A data: address, empty for none.
    photo: str = ""


class CapabilitiesOut(BaseModel):
    team: CapabilitiesTeam
    person: CapabilitiesPerson
    plugins: list[str]
    items: PluginItemsOut


def _items_out(items: dict[str, list[Item]]) -> PluginItemsOut:
    return PluginItemsOut(
        **{place: [PluginItemOut.model_validate(i) for i in found] for place, found in items.items()}
    )


def _plugins_out(views: list[PluginView]) -> list[PluginOut]:
    return [
        PluginOut(
            key=view.meta.key,
            version=view.meta.version,
            label=view.meta.label,
            description=view.meta.description,
            requires=list(view.meta.requires),
            audience=view.meta.audience,
            core=view.meta.core,
            pauses=view.meta.pauses,
            contributes=PluginItemsOut.model_validate(view.meta.contributes),
            settings=[PluginSettingOut.model_validate(s) for s in view.meta.settings],
            enabled=view.enabled,
            locked=view.locked,
        )
        for view in views
    ]


async def _switch(
    state: PluginStateService, key: str, body: PluginSwitchIn, tenant_id: str, actor: AdminUser
) -> None:
    try:
        await state.switch(
            key, enabled=body.enabled, tenant_id=tenant_id, actor=actor, together=body.together
        )
    except PluginSwitchError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    # Saved before answering: the panel asks for its capabilities again right away.
    await state.session.commit()


@router.get("/meta/capabilities", response_model=CapabilitiesOut)
async def api_capabilities(
    current_admin: AdminUser = Depends(get_current_api_admin),
    state: PluginStateService = Depends(get_plugin_state),
) -> CapabilitiesOut:
    """Who is asking, and everything the panel shows them."""
    tenant, role = current_admin.tenant, current_admin.role
    return CapabilitiesOut(
        team=CapabilitiesTeam(slug=tenant.slug, name=tenant.name, status=tenant.status),
        person=CapabilitiesPerson(
            name=current_admin.full_name, email=current_admin.email, role=role,
            photo=current_admin.photo or "",
        ),
        plugins=await state.keys_on(tenant.id, role),
        items=_items_out(await state.items(tenant.id, role)),
    )


@router.get("/plugins", response_model=list[PluginOut])
async def api_plugins(
    current_admin: AdminUser = Depends(require_platform_admin),
    state: PluginStateService = Depends(get_plugin_state),
) -> list[PluginOut]:
    return _plugins_out(await state.for_team(current_admin.tenant_id))


@router.put("/plugins/{key}", response_model=list[PluginOut])
async def api_switch_plugin(
    key: str,
    body: PluginSwitchIn,
    current_admin: AdminUser = Depends(require_platform_admin),
    state: PluginStateService = Depends(get_plugin_state),
) -> list[PluginOut]:
    """Switch a plugin for the signed-in person's team. Answers the list as it is now."""
    await _switch(state, key, body, current_admin.tenant_id, current_admin)
    return _plugins_out(await state.for_team(current_admin.tenant_id))


async def _offered(state: PluginStateService, key: str, tenant_id: str) -> None:
    if all(view.meta.key != key for view in await state.for_team(tenant_id)):
        raise HTTPException(status_code=404, detail="Plugin not found.")


@router.get("/plugins/{key}/settings", response_model=dict[str, str])
async def api_plugin_settings(
    key: str,
    current_admin: AdminUser = Depends(require_platform_admin),
    state: PluginStateService = Depends(get_plugin_state),
) -> dict[str, str]:
    """What the team set for a plugin, by the setting's key. `/plugins` says which there are."""
    await _offered(state, key, current_admin.tenant_id)
    return await plugin_settings(state.session, key, current_admin.tenant_id)


@router.patch("/plugins/{key}/settings", response_model=dict[str, str])
async def api_change_plugin_settings(
    key: str,
    changes: dict[str, str],
    current_admin: AdminUser = Depends(require_platform_admin),
    state: PluginStateService = Depends(get_plugin_state),
) -> dict[str, str]:
    """Set some of a plugin's settings for the signed-in person's team. Answers all of them."""
    await _offered(state, key, current_admin.tenant_id)
    try:
        now = await change_plugin_settings(state.session, current_admin, key, changes)
    except PluginSettingError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    await state.session.commit()
    return now


@router.get("/admin/plugins", response_model=list[PluginOut])
async def api_platform_plugins(
    _: AdminUser = Depends(require_platform_admin),
    state: PluginStateService = Depends(get_plugin_state),
) -> list[PluginOut]:
    return _plugins_out(await state.for_platform())


@router.put("/admin/plugins/{key}", response_model=list[PluginOut])
async def api_switch_platform_plugin(
    key: str,
    body: PluginSwitchIn,
    current_admin: AdminUser = Depends(require_platform_admin),
    state: PluginStateService = Depends(get_plugin_state),
) -> list[PluginOut]:
    """Switch a plugin for every team."""
    await _switch(state, key, body, PLATFORM, current_admin)
    return _plugins_out(await state.for_platform())


@router.get("/status", response_model=StatusResponse)
async def api_status(request: Request) -> StatusResponse:
    """PUBLIC platform status page feed. Liveness of the control plane + configured providers,
    cached 30s so public traffic can't amplify into provider load."""
    from datetime import UTC

    from app.services.docker_engine import DockerEngine

    async def compute() -> dict:
        http = request.app.state.http_client
        cache = request.app.state.cache
        components: list[dict] = [
            {"name": "Control plane API", "status": "operational", "detail": "Responding"}
        ]

        try:
            await DockerEngine(docker_bin=request.state.settings.docker_bin).list_stacks()
            components.append({"name": "Applications", "status": "operational", "detail": "Reachable"})
        except DockerEngineError as exc:
            components.append({"name": "Applications", "status": "degraded", "detail": str(exc)[:120]})

        cloudflare = CloudflareClient.from_settings(http_client=http, cache=cache)
        if cloudflare.is_configured():
            try:
                await cloudflare.list_zones()
                components.append({"name": "DNS", "status": "operational", "detail": "Reachable"})
            except ProviderAPIError as exc:
                components.append({"name": "DNS", "status": "degraded", "detail": str(exc)[:120]})

        settings = request.state.settings
        if settings.openrouter_runtime_key or settings.openrouter_provisioning_key:
            components.append({"name": "AI gateway", "status": "operational", "detail": "Configured"})

        statuses = {c["status"] for c in components}
        overall = "down" if "down" in statuses else "degraded" if "degraded" in statuses else "operational"
        return {"overall": overall, "updated_at": datetime.now(UTC).isoformat(), "components": components}

    data = await request.app.state.cache.get_or_set("status:public", 30, compute)
    return StatusResponse(
        overall=data["overall"],
        updated_at=data["updated_at"],
        components=[StatusComponent(**c) for c in data["components"]],
    )
