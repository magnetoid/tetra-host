"""What `/api/v1/team` and invitations take and answer."""

from pydantic import BaseModel, Field

from app.modules.team.reach import ProjectToGive, ReachIn, ReachOut


class TeamMemberSummary(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    is_active: bool
    last_login_at: str = ""
    created_at: str = ""
    photo: str = ""
    # How many AI apps they have connected. Only told to those who can disconnect them.
    ai_apps: int = 0
    # What they can reach. Only told to owners.
    reach: ReachOut | None = None


class TeamInviteSummary(BaseModel):
    id: str
    email: str
    role: str
    status: str
    created_at: str = ""
    expires_at: str = ""
    reach: ReachOut | None = None


class TeamResponse(BaseModel):
    members: list[TeamMemberSummary]
    invites: list[TeamInviteSummary]
    # What a member can be given. Only told to owners.
    projects: list[ProjectToGive] = []


class InviteCreateRequest(BaseModel):
    email: str = Field(..., max_length=254)
    role: str = "member"
    # Without it: everything.
    reach: ReachIn | None = None


class InviteCreateResponse(BaseModel):
    invite: TeamInviteSummary
    # Raw token + ready-to-share URL — returned exactly once, never re-fetchable.
    token: str
    accept_url: str
    # The panel mailed the link too. False while email isn't set up, or after 20 in an hour.
    emailed: bool = False


class InvitePreviewResponse(BaseModel):
    tenant_name: str
    email: str
    role: str


class AcceptInviteRequest(BaseModel):
    token: str = Field(..., min_length=1)
    full_name: str = Field(..., min_length=1, max_length=120)
    password: str = Field(..., max_length=200)


class RoleChangeRequest(BaseModel):
    role: str


class ReachChangeResponse(BaseModel):
    member: TeamMemberSummary
    # Apps that a push no longer deploys, because this person had set that up.
    pushes_off: list[str]
    # Those that a push deploys, set up before the panel kept by whom.
    pushes_unknown: list[str]
