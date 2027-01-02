"""`/api/v1/team`: who is in it, and invitations to it."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import AuthResponse, admin_summary, when
from app.api.deps import get_current_api_admin, require_tenant_owner
from app.api.security import create_api_token
from app.db import DB_SESSION
from app.models import AdminUser, Tenant
from app.models.admin import ROLE_OWNER, ROLE_PLATFORM_ADMIN
from app.models.api_token import KIND_MCP
from app.modules.team.reach import ProjectToGive, ReachIn, ReachOut, TeamReach, in_words
from app.modules.team.schemas import (
    AcceptInviteRequest,
    InviteCreateRequest,
    InviteCreateResponse,
    InvitePreviewResponse,
    ReachChangeResponse,
    RoleChangeRequest,
    TeamInviteSummary,
    TeamMemberSummary,
    TeamResponse,
)
from app.modules.team.service import TeamService
from app.services.api_tokens import ApiTokenService
from app.services.audit import record
from app.services.sign_in_limits import SignInLimits

router = APIRouter(prefix="/api/v1", tags=["api"])


def _team_member_summary(m: AdminUser, ai_apps: int = 0, reach: ReachOut | None = None) -> TeamMemberSummary:
    return TeamMemberSummary(
        id=m.id,
        email=m.email,
        full_name=m.full_name,
        role=m.role,
        is_active=m.is_active,
        last_login_at=when(m.last_login_at),
        created_at=when(m.created_at),
        photo=m.photo or "",
        ai_apps=ai_apps,
        reach=reach,
    )


def _team_invite_summary(i, reach: ReachOut | None = None) -> TeamInviteSummary:
    return TeamInviteSummary(
        id=i.id,
        email=i.email,
        role=i.role,
        status=i.status,
        created_at=when(i.created_at),
        expires_at=when(i.expires_at),
        reach=reach,
    )


def _say_written_down(session: AsyncSession, admin: AdminUser, reaches: TeamReach) -> None:
    for project, domain in reaches.written_down:
        record(session, admin, "mail.project_add", f"{admin.tenant_id}/{project}", domain)


@router.get("/team", response_model=TeamResponse)
async def api_team(
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(get_current_api_admin),
) -> TeamResponse:
    service = TeamService(session)
    members = await service.list_members(current_admin.tenant_id)
    invites = await service.list_invites(current_admin.tenant_id)
    ai_apps: dict[str, int] = {}
    reach: dict[str, ReachOut] = {}
    invited: dict[str, ReachOut] = {}
    projects: list[ProjectToGive] = []
    if current_admin.role in {ROLE_OWNER, ROLE_PLATFORM_ADMIN}:
        ai_apps = await ApiTokenService(session, KIND_MCP).count_by_person(current_admin.tenant_id)
        reaches = TeamReach(session, current_admin.tenant_id)
        reach, invited = await reaches.of(members), await reaches.invited(invites)
        projects = await reaches.to_give()
    return TeamResponse(
        members=[_team_member_summary(m, ai_apps.get(m.id, 0), reach.get(m.id)) for m in members],
        invites=[_team_invite_summary(i, invited.get(i.id)) for i in invites],
        projects=projects,
    )


@router.post("/team/invites", response_model=InviteCreateResponse)
async def api_create_invite(
    payload: InviteCreateRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_tenant_owner),
) -> InviteCreateResponse:
    team, reaches = TeamService(session), TeamReach(session, current_admin.tenant_id)
    kept = await reaches.to_keep(payload.role.strip().lower(), payload.reach) if payload.reach else ""
    invite, raw_token = await team.create_invite(
        current_admin.tenant_id, current_admin, payload.email, payload.role, reach=kept
    )
    reach = (await reaches.invited([invite]))[invite.id]
    what = f"{invite.role}, {in_words(reach)}" if kept else invite.role
    record(session, current_admin, "team.invite", invite.email, what)
    _say_written_down(session, current_admin, reaches)
    # Saved now: the session commits only after the answer has gone out, and the link may be used
    # at once.
    await session.commit()
    # Relative path — the console prepends its own origin to build the share URL.
    return InviteCreateResponse(
        invite=_team_invite_summary(invite, reach),
        token=raw_token,
        accept_url=f"/auth/accept-invite?token={raw_token}",
        emailed=team.emailed,
    )


@router.delete("/team/invites/{invite_id}")
async def api_revoke_invite(
    invite_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_tenant_owner),
) -> dict[str, bool]:
    invite = await TeamService(session).revoke_invite(current_admin.tenant_id, invite_id)
    record(session, current_admin, "team.invite_cancel", invite.email)
    return {"ok": True}


@router.post("/team/members/{member_id}/role", response_model=TeamMemberSummary)
async def api_change_member_role(
    member_id: str,
    payload: RoleChangeRequest,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_tenant_owner),
) -> TeamMemberSummary:
    member = await TeamService(session).change_role(
        current_admin.tenant_id, member_id, payload.role
    )
    record(session, current_admin, "team.role", member.email, member.role)
    reach = await TeamReach(session, current_admin.tenant_id).of([member])
    return _team_member_summary(member, reach=reach[member.id])


@router.put("/team/members/{member_id}/reach", response_model=ReachChangeResponse)
async def api_change_member_reach(
    member_id: str,
    payload: ReachIn,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_tenant_owner),
) -> ReachChangeResponse:
    """What a member can reach from now on: everything, or only some projects."""
    reaches = TeamReach(session, current_admin.tenant_id)
    member, pushes_off, pushes_unknown = await reaches.give(member_id, payload)
    reach = (await reaches.of([member]))[member.id]
    record(session, current_admin, "team.reach", member.email, in_words(reach))
    _say_written_down(session, current_admin, reaches)
    return ReachChangeResponse(
        member=_team_member_summary(member, reach=reach), pushes_off=pushes_off, pushes_unknown=pushes_unknown
    )


@router.delete("/team/members/{member_id}", response_model=TeamMemberSummary)
async def api_remove_member(
    member_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_tenant_owner),
) -> TeamMemberSummary:
    member = await TeamService(session).remove_member(
        current_admin.tenant_id, member_id, current_admin
    )
    record(session, current_admin, "team.remove", member.email)
    return _team_member_summary(member)


@router.delete("/team/members/{member_id}/ai-apps")
async def api_disconnect_member_ai_apps(
    member_id: str,
    session: AsyncSession = DB_SESSION,
    current_admin: AdminUser = Depends(require_tenant_owner),
) -> dict[str, int]:
    """Disconnect every AI app of one person. They stay in the team and can connect again."""
    member = await TeamService(session).member(current_admin.tenant_id, member_id)
    disconnected = await ApiTokenService(session, KIND_MCP).revoke_all(member)
    if disconnected:
        record(session, current_admin, "team.ai_apps", member.email, str(disconnected))
    return {"disconnected": disconnected}


@router.get("/auth/invite", response_model=InvitePreviewResponse)
async def api_preview_invite(
    token: str,
    session: AsyncSession = DB_SESSION,
) -> InvitePreviewResponse:
    """Public — resolve a redeemable invite so the accept page can show who/what
    it's for. 404 for unknown/expired/used tokens (no information leak)."""
    invite = await TeamService(session).peek_invite(token)
    if invite is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invite is invalid or expired.")
    tenant = await session.get(Tenant, invite.tenant_id)
    return InvitePreviewResponse(
        tenant_name=tenant.name if tenant else "",
        email=invite.email,
        role=invite.role,
    )


@router.post("/auth/accept-invite", response_model=AuthResponse)
async def api_accept_invite(
    request: Request,
    payload: AcceptInviteRequest,
    session: AsyncSession = DB_SESSION,
) -> AuthResponse:
    """Public — redeem an invite to create the teammate's login, then sign them in. Somebody
    who comes back and has a second step gets no token: they sign in with it."""
    async with SignInLimits.of(request).attempt():
        admin = await TeamService(session).accept_invite(
            payload.token, payload.full_name, payload.password
        )
    token = "" if admin.totp_enabled else create_api_token(request.state.settings, admin)
    return AuthResponse(token=token, admin=admin_summary(admin))
