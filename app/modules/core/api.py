"""`/api/v1/meta/capabilities`, `/plugins` and `/admin/plugins`: what the panel is built from; and
`/status`: whether it works, open to everybody.

The team is always the signed-in person's own, so no address names one. Only platform admins see
and change plugins, also those of their own team (ADR 0020).
"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import (
    get_current_api_admin,
    get_plugin_state,
    require_platform_admin,
)
from app.models import AdminUser
from app.modules.core.schemas import StatusResponse
from app.modules.core.status import platform_status
from app.plugins import Item
from app.services.plugin_settings import (
    change_plugin_settings,
    plugin_settings,
)
from app.services.plugin_state import (
    PLATFORM,
    PluginStateService,
    PluginView,
)
from app.services.reach import is_limited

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
    for_limited: str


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
    use_cards: list[PluginItemOut]
    project_numbers: list[PluginItemOut]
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
    # "chosen": only the projects they were given.
    reach: Literal["all", "chosen"] = "all"
    # A member who may also change the account's mail.
    looks_after_mail: bool = False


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
    await state.switch(
        key, enabled=body.enabled, tenant_id=tenant_id, actor=actor, together=body.together
    )
    # Saved before answering: the panel asks for its capabilities again right away.
    await state.session.commit()


@router.get("/meta/capabilities", response_model=CapabilitiesOut)
async def api_capabilities(
    current_admin: AdminUser = Depends(get_current_api_admin),
    state: PluginStateService = Depends(get_plugin_state),
) -> CapabilitiesOut:
    """Who is asking, and everything the panel shows them."""
    tenant, role = current_admin.tenant, current_admin.role
    limited = is_limited(current_admin)
    return CapabilitiesOut(
        team=CapabilitiesTeam(slug=tenant.slug, name=tenant.name, status=tenant.status),
        person=CapabilitiesPerson(
            name=current_admin.full_name, email=current_admin.email, role=role,
            photo=current_admin.photo or "", reach="chosen" if limited else "all",
            looks_after_mail=current_admin.looks_after_mail,
        ),
        plugins=await state.keys_on(tenant.id, role),
        items=_items_out(await state.items(tenant.id, role, limited=limited)),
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
    now = await change_plugin_settings(state.session, current_admin, key, changes)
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
    """Whether the platform works. Open to everybody."""
    return await platform_status(request)
