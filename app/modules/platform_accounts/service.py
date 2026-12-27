"""Every account on the platform: who owns it, who is in it, what it uses, and new ones."""

from __future__ import annotations

import asyncio
import unicodedata
from collections import defaultdict

from fastapi import Request
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, Plan, Tenant, TenantInvite, TenantResource, WorkspaceProject
from app.models.admin import ROLE_OWNER
from app.models.tenant import TENANT_ACTIVE, TENANT_PENDING, TENANT_REJECTED
from app.models.tenant_resource import (
    PROVIDER_MAILCOW,
    RESOURCE_TYPE_DNS_ZONE,
    RESOURCE_TYPE_MAIL_DOMAIN,
)
from app.modules.auth.service import AuthService
from app.modules.console.service import ConsoleService
from app.modules.console.view import aware
from app.modules.mail.service import MailService
from app.modules.plans.service import PlanService
from app.modules.platform_accounts.schemas import (
    AccountDetail,
    AccountInvite,
    AccountMade,
    AccountPerson,
    AccountRow,
    AccountUse,
    OwnerLink,
    OwnerName,
)
from app.modules.team.service import TeamService, one_at_a_time
from app.modules.workspaces.service import slugify
from app.services.audit import record
from app.services.http import ProviderAPIError
from app.services.quota import QuotaService
from app.services.tenant_resources import TenantResourceFilter

LONGEST_NAME = 120
# How long the page of an account waits for the mail server.
MAIL_SECONDS = 5

NO_ACCOUNT = "There is no account here."
PANELS_OWN = "This is the panel's own account, so it can't get an owner."
TAKEN = "That email already belongs to somebody in another account."


class AccountError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def short_name(name: str) -> str:
    """`Harbor Café` → `harbor-cafe`. Letters that have no Latin form are left out."""
    letters = unicodedata.normalize("NFKD", name.lower().replace("đ", "dj"))
    return slugify("".join(c for c in letters if not unicodedata.combining(c)), fallback="account", max_length=50)


class AccountsService:
    def __init__(self, session: AsyncSession, request: Request, admin: AdminUser) -> None:
        self.session = session
        self.request = request
        self.admin = admin
        self.auth = AuthService(session)
        self.team = TeamService(session)

    # ── Looking ───────────────────────────────────────────────────

    async def list(self, *, limit: int, offset: int) -> list[AccountRow]:
        """Those that wait for approval first, then by name."""
        waiting = case((Tenant.status == TENANT_PENDING, 0), else_=1)
        accounts = await self.session.scalars(
            select(Tenant).order_by(waiting, func.lower(Tenant.name), Tenant.id).limit(limit).offset(offset)
        )
        return await self._rows(accounts.all())

    async def _rows(self, accounts) -> list[AccountRow]:
        ids = [a.id for a in accounts]
        people: dict[str, list[AdminUser]] = defaultdict(list)
        for person in await self.session.scalars(
            select(AdminUser)
            .where(AdminUser.tenant_id.in_(ids), AdminUser.is_active.is_(True))
            .order_by(AdminUser.created_at, AdminUser.id)
        ):
            people[person.tenant_id].append(person)
        projects = dict(
            (
                await self.session.execute(
                    select(WorkspaceProject.tenant_id, func.count())
                    .where(WorkspaceProject.tenant_id.in_(ids))
                    .group_by(WorkspaceProject.tenant_id)
                )
            ).all()
        )
        plans = dict((await self.session.execute(select(Plan.id, Plan.key))).all())
        return [
            AccountRow(
                slug=a.slug, name=a.name, status=a.status, plan_key=plans.get(a.plan_id or "", ""),
                is_platform=a.is_platform_scope,
                owners=[
                    OwnerName(name=p.full_name, email=p.email)
                    for p in people[a.id] if p.role == ROLE_OWNER
                ],
                people=len(people[a.id]), projects=projects.get(a.id, 0),
                last_sign_in=max(
                    (aware(p.last_login_at) for p in people[a.id] if p.last_login_at), default=None
                ),
            )
            for a in accounts
        ]

    async def one(self, slug: str) -> AccountDetail:
        account = await self._account(slug)
        # First, because it may give apps and projects to each other, and saves.
        project_list = await ConsoleService(
            self.session, self.admin, self.request, team=account.id
        ).projects()
        [row] = await self._rows([account])
        members = [m for m in await self.team.list_members(account.id) if m.is_active]
        invites = await self.team.list_invites(account.id)
        plan = await self._plan_of(account)
        return AccountDetail(
            **row.model_dump(),
            plan_name=plan.name if plan else "",
            team=[_person(m) for m in members],
            invites=[
                AccountInvite(id=i.id, email=i.email, role=i.role, expires_at=aware(i.expires_at))
                for i in invites
            ],
            use=await self._use(account, plan),
            project_list=project_list,
        )

    async def _account(self, slug: str) -> Tenant:
        account = await self.auth.get_tenant_by_slug(slug)
        if account is None:
            raise AccountError(NO_ACCOUNT, 404)
        return account

    async def _plan_of(self, account: Tenant) -> Plan | None:
        """An account without a plan of its own has the limits of the one new accounts start on."""
        own = await self.session.get(Plan, account.plan_id) if account.plan_id else None
        return own or await PlanService(self.session).get_default()

    async def _use(self, account: Tenant, plan: Plan | None) -> AccountUse:
        limits = None if account.is_platform_scope else plan
        domains = await self.session.scalar(
            select(func.count()).select_from(TenantResource).where(
                TenantResource.tenant_id == account.id,
                TenantResource.resource_type == RESOURCE_TYPE_DNS_ZONE,
            )
        )
        return AccountUse(
            apps=(await QuotaService(self.session, account.id).usage())["apps"],
            domains=domains or 0,
            mailboxes=await self._mailboxes(account),
            apps_limit=limits.max_apps if limits else None,
            # Here 0 means no limit. Of apps and mailboxes it allows none.
            domains_limit=(limits.max_domains or None) if limits else None,
            mailboxes_limit=limits.max_mailboxes if limits else None,
        )

    async def _mailboxes(self, account: Tenant) -> int | None:
        """``None`` when the mail server doesn't say in time."""
        has_mail = await self.session.scalar(
            select(TenantResource.id).where(
                TenantResource.tenant_id == account.id,
                TenantResource.provider == PROVIDER_MAILCOW,
                TenantResource.resource_type == RESOURCE_TYPE_MAIL_DOMAIN,
            ).limit(1)
        )
        if has_mail is None:
            return 0
        mail = MailService(self.request)
        if not mail.client.is_configured():
            return None
        try:
            everything = await asyncio.wait_for(mail.load(), MAIL_SECONDS)
        except (ProviderAPIError, TimeoutError):
            return None
        _, mailboxes = await TenantResourceFilter(self.session, account.id).filter_mail(*everything)
        return len(mailboxes)

    # ── Changing ──────────────────────────────────────────────────

    async def create(self, name: str, owner_email: str, plan_key: str) -> AccountMade:
        """The account, and the link for its owner. Nothing is kept when any of it fails."""
        name = " ".join(name.split())
        if not name or len(name) > LONGEST_NAME:
            raise AccountError(f"Enter a name of at most {LONGEST_NAME} characters.", 422)
        plan = await self._chosen_plan(plan_key)
        email = self._email(owner_email)
        # Before anything is looked up, so that two at once don't take the same email or name. It is
        # also what makes this one transaction on SQLite, where a savepoint alone would be kept.
        await one_at_a_time(self.session, self.admin.tenant_id)
        if await self._somebody(email):
            raise AccountError(TAKEN, 409)
        account = await self._add(name, plan)
        record(self.session, self.admin, "account.create", account.slug, name, account=account.id)
        link = await self._link(account, email)
        [row] = await self._rows([account])
        return AccountMade(account=row, link=link)

    async def _chosen_plan(self, key: str) -> Plan | None:
        key = key.strip().lower()
        if not key:
            return await PlanService(self.session).get_default()
        plan = await self.session.scalar(select(Plan).where(Plan.key == key))
        if plan is None:
            raise AccountError(f"There is no plan with the key {key}.", 422)
        if plan.is_archived:
            raise AccountError(f"{plan.name} is archived. Choose another plan.", 422)
        return plan

    def _email(self, given: str) -> str:
        email = self.auth.normalize_email(given)
        name, at, domain = email.partition("@")
        if not (name and at and domain) or "@" in domain or len(email) > 254 or " " in email:
            raise AccountError("Enter the owner's email address.", 422)
        return email

    async def _somebody(self, email: str) -> bool:
        """Whether an email can't be used any more, also because its person was removed."""
        return (
            self.auth.is_reserved_email(email) or await self.auth.get_admin_by_email(email) is not None
        )

    async def _add(self, name: str, plan: Plan | None) -> Tenant:
        wanted = short_name(name)
        for _ in range(2):
            # `default` is the panel's own account, also where that has another short name.
            taken = {"default"} | set(
                await self.session.scalars(
                    select(Tenant.slug).where(Tenant.slug.startswith(wanted, autoescape=True))
                )
            )
            slug, number = wanted, 1
            while slug in taken:
                number += 1
                slug = f"{wanted}-{number}"
            account = Tenant(
                name=name, slug=slug, status=TENANT_ACTIVE, plan_id=plan.id if plan else None
            )
            try:
                async with self.session.begin_nested():
                    self.session.add(account)
            except IntegrityError:
                continue  # Somebody took it a moment ago.
            return account
        raise AccountError("Another account with this name was just made. Try again.", 409)

    async def invite_owner(self, slug: str, email: str) -> OwnerLink:
        """A link that makes an owner. One made before for the same email stops working."""
        account = await self._account(slug)
        if account.is_platform_scope:
            raise AccountError(PANELS_OWN, 422)
        if account.status == TENANT_REJECTED:
            raise AccountError("This account was rejected, so it can't get an owner.", 422)
        email = self._email(email)
        person = await self.auth.get_admin_by_email(email)
        here = person is not None and person.tenant_id == account.id
        if here and person.is_active:
            raise AccountError(
                "They are in this account already. Make them an owner in the list of people.", 409
            )
        # Somebody who was removed from this account comes back with the link.
        if not here and await self._somebody(email):
            raise AccountError(TAKEN, 409)
        return await self._link(account, email)

    async def _link(self, account: Tenant, email: str) -> OwnerLink:
        invite: TenantInvite
        invite, token = await self.team.create_invite(account.id, self.admin, email, as_owner=True)
        record(self.session, self.admin, "team.invite", email, ROLE_OWNER, account=account.id)
        return OwnerLink(
            email=email, accept_url=f"/auth/accept-invite?token={token}", expires_at=aware(invite.expires_at),
            emailed=self.team.emailed,
        )

    async def cancel_invite(self, slug: str, invite_id: str) -> None:
        """So that a link sent to a wrong address stops working."""
        account = await self._account(slug)
        invite = await self.team.revoke_invite(account.id, invite_id)
        record(self.session, self.admin, "team.invite_cancel", invite.email, account=account.id)

    async def change_role(self, slug: str, person_id: str, role: str) -> AccountPerson:
        account = await self._account(slug)
        # An owner there would see what every account has.
        if account.is_platform_scope and role.strip().lower() == ROLE_OWNER:
            raise AccountError(PANELS_OWN, 422)
        person = await self.team.change_role(account.id, person_id, role)
        record(self.session, self.admin, "team.role", person.email, person.role, account=account.id)
        return _person(person)


def _person(m: AdminUser) -> AccountPerson:
    return AccountPerson(
        id=m.id, name=m.full_name, email=m.email, role=m.role,
        second_step=m.totp_enabled,
        last_sign_in=aware(m.last_login_at) if m.last_login_at else None,
    )
