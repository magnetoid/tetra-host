"""What `/api/v1/admin/accounts` asks for and answers."""

from datetime import datetime

from pydantic import BaseModel, Field

from app.modules.console.view import ProjectSummaryOut


class NewAccount(BaseModel):
    # Their lengths and form are checked by the service, which says in a sentence what is wrong.
    name: str
    owner_email: str
    # Empty for the plan that new accounts start on.
    plan_key: str = ""


class NewOwner(BaseModel):
    email: str


class RoleIn(BaseModel):
    role: str = Field(max_length=20)


class OwnerName(BaseModel):
    name: str
    email: str


class AccountRow(BaseModel):
    slug: str
    name: str
    status: str
    # Empty without a plan of its own.
    plan_key: str
    # The panel's own account.
    is_platform: bool
    owners: list[OwnerName]
    people: int
    projects: int
    # The latest of its people.
    last_sign_in: datetime | None


class AccountPerson(BaseModel):
    id: str
    name: str
    email: str
    role: str
    second_step: bool
    last_sign_in: datetime | None


class AccountInvite(BaseModel):
    """An invitation that wasn't used yet. It may have run out."""

    id: str
    email: str
    role: str
    expires_at: datetime


class AccountUse(BaseModel):
    apps: int
    domains: int
    # None when the mail server didn't answer.
    mailboxes: int | None
    # None without a limit.
    apps_limit: int | None
    domains_limit: int | None
    mailboxes_limit: int | None


class AccountDetail(AccountRow):
    plan_name: str
    team: list[AccountPerson]
    invites: list[AccountInvite]
    use: AccountUse
    project_list: list[ProjectSummaryOut]


class OwnerLink(BaseModel):
    """Answered once: only a hash of the link is kept."""

    email: str
    # Without the console's address, which the backend doesn't know.
    accept_url: str
    expires_at: datetime
    # The panel mailed the link too. False while its email isn't set up.
    emailed: bool = False


class AccountMade(BaseModel):
    account: AccountRow
    link: OwnerLink


class TenantCreateRequest(BaseModel):
    name: str
    slug: str


class TenantAdminCreateRequest(BaseModel):
    tenant_slug: str
    email: str
    full_name: str
    password: str


class TenantResourceSummary(BaseModel):
    id: str
    tenant_id: str
    tenant_slug: str
    tenant_name: str
    provider: str
    resource_type: str
    external_id: str
    display_name: str


class TenantResourceCreateRequest(BaseModel):
    tenant_slug: str
    provider: str
    resource_type: str
    external_id: str
    display_name: str
