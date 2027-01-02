"""Team / RBAC service.

Turns a single-owner tenant into a multi-user team: the owner mints
share-anywhere invite links (no email dependency on the box), invitees redeem
them to create their own login scoped to the tenant with a bounded role, and
the owner can change roles or deactivate members. All operations are strictly
tenant-scoped and fail closed.
"""

import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, OutgoingMail, Tenant, TenantInvite
from app.models.admin import ROLE_OWNER, ROLE_PLATFORM_ADMIN
from app.models.api_token import KIND_API, KIND_MCP
from app.models.team import (
    GIVABLE_ROLES,
    INVITABLE_ROLES,
    INVITE_ACCEPTED,
    INVITE_PENDING,
    INVITE_REVOKED,
    INVITE_TTL_DAYS,
    ROLE_MEMBER,
)
from app.modules.auth.service import AuthService
from app.services import mail_texts
from app.services.api_tokens import ApiTokenService
from app.services.audit import record
from app.services.outbox import Outbox, console_link, one_address
from app.services.reach_given import set_as_invited, set_reach
from app.services.refusals import Refused
from app.services.sign_in_limits import WrongSecret

logger = logging.getLogger(__name__)

INVITE_GONE = "This invite link is invalid or has expired."
LAST_OWNER = "An account must keep at least one owner."
# A team's invitations that the panel mails in an hour. More are made, and their links shown, unmailed.
INVITES_MAILED_AN_HOUR = 20


class TeamError(Refused):
    """User-facing team-management error (maps to 4xx in the route layer)."""


class InviteNotFound(TeamError, WrongSecret):
    """No such invite, or not any more. Counts as a guess."""


async def one_at_a_time(session: AsyncSession, tenant_id: str) -> None:
    """Whoever changes the owners of an account waits here for the one before to be done, so that
    two owners who push each other out at the same moment don't both count two. It has to be a
    write: SQLite has no other lock, and starts a transaction only with the first one."""
    await session.execute(
        update(Tenant)
        .where(Tenant.id == tenant_id)
        .values(name=Tenant.name, updated_at=Tenant.updated_at)
        .execution_options(synchronize_session=False)
    )


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class TeamService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.auth = AuthService(session)
        # Whether the last invitation made here was also mailed.
        self.emailed = False

    # ── Reads ────────────────────────────────────────────────────────────
    async def list_members(self, tenant_id: str) -> list[AdminUser]:
        result = await self.session.execute(
            select(AdminUser)
            .where(AdminUser.tenant_id == tenant_id)
            .order_by(AdminUser.created_at.asc())
        )
        return list(result.scalars().all())

    async def list_invites(self, tenant_id: str) -> list[TenantInvite]:
        result = await self.session.execute(
            select(TenantInvite)
            .where(
                TenantInvite.tenant_id == tenant_id,
                TenantInvite.status == INVITE_PENDING,
            )
            .order_by(TenantInvite.created_at.desc())
        )
        return list(result.scalars().all())

    async def _active_owner_count(self, tenant_id: str) -> int:
        count = await self.session.scalar(
            select(func.count()).select_from(AdminUser).where(
                AdminUser.tenant_id == tenant_id,
                AdminUser.role == ROLE_OWNER,
                AdminUser.is_active.is_(True),
            )
        )
        return count or 0

    async def member(self, tenant_id: str, member_id: str) -> AdminUser:
        result = await self.session.execute(
            select(AdminUser).where(
                AdminUser.id == member_id,
                AdminUser.tenant_id == tenant_id,
            )
            # As they are now, also when this request has read them before.
            .execution_options(populate_existing=True)
        )
        member = result.scalar_one_or_none()
        if member is None:
            # 404, never leak whether the id exists in another tenant.
            raise TeamError("Member not found.", status_code=404)
        return member

    # ── Invites ──────────────────────────────────────────────────────────
    async def create_invite(
        self, tenant_id: str, inviter: AdminUser, email: str, role: str = "", *, as_owner: bool = False,
        reach: str = "",
    ) -> tuple[TenantInvite, str]:
        """Create a pending invite. Returns (invite, raw_token). The raw token
        is shown to the inviter exactly once; only its hash is stored. ``as_owner`` is for
        platform admins: a team invites admins and members. ``reach`` is from ``TeamReach.to_keep``."""
        role = ROLE_OWNER if as_owner else (role or "").strip().lower()
        if not as_owner and role not in INVITABLE_ROLES:
            raise TeamError("Role must be 'admin' or 'member'.")

        normalized = self.auth.normalize_email(email)
        if not one_address(normalized or ""):
            raise TeamError("A valid email is required.")

        # Already an active member of THIS tenant → nothing to invite.
        existing = await self.auth.get_admin_by_email(normalized)
        if existing is not None and existing.tenant_id == tenant_id and existing.is_active:
            raise TeamError("That person is already on your team.")
        # Email belongs to an account in ANOTHER tenant — one login per email.
        if self.auth.is_reserved_email(normalized) or (
            existing is not None
            and (existing.tenant_id != tenant_id or existing.role == ROLE_PLATFORM_ADMIN)
        ):
            raise TeamError("That email is already registered to another account.")

        # Dedupe: revoke any outstanding pending invite for the same email.
        prior = await self.session.execute(
            select(TenantInvite).where(
                TenantInvite.tenant_id == tenant_id,
                TenantInvite.email == normalized,
                TenantInvite.status == INVITE_PENDING,
            )
        )
        for stale in prior.scalars().all():
            stale.status = INVITE_REVOKED

        raw_token = secrets.token_urlsafe(32)
        invite = TenantInvite(
            tenant_id=tenant_id,
            email=normalized,
            role=role,
            token_hash=_hash_token(raw_token),
            status=INVITE_PENDING,
            invited_by_id=inviter.id,
            reach=reach,
        )
        self.session.add(invite)
        await self.session.flush()
        logger.info(
            "invite %s created for tenant %s (role %s, by admin %s)",
            invite.id, tenant_id, role, inviter.id,
        )
        self.emailed = await self._mail_invite(invite, inviter, raw_token, as_owner)
        return invite, raw_token

    async def _mail_invite(self, invite: TenantInvite, inviter: AdminUser, raw_token: str, as_owner: bool) -> bool:
        """Mail the link, if email is set up. The invitation is made either way."""
        try:
            link = console_link(f"/auth/accept-invite?token={raw_token}")
            if link is None:
                return False
            team = await self.session.get(Tenant, invite.tenant_id)
            name = team.name if team is not None else ""
            if as_owner:
                kind, text = "owner_link", mail_texts.owner_invitation(name, link, INVITE_TTL_DAYS)
            else:
                # So that a team can't be used to send mail to strangers in bulk.
                lately = await self.session.scalar(
                    select(func.count())
                    .select_from(OutgoingMail)
                    .where(
                        OutgoingMail.tenant_id == invite.tenant_id,
                        OutgoingMail.kind == "invite",
                        OutgoingMail.created_at > datetime.now(UTC) - timedelta(hours=1),
                    )
                )
                if (lately or 0) >= INVITES_MAILED_AN_HOUR:
                    return False
                kind, text = "invite", mail_texts.invitation(name, inviter.email, link, INVITE_TTL_DAYS)
            return await Outbox(self.session).tell(kind, invite.email, text, tenant_id=invite.tenant_id)
        except Exception:  # noqa: BLE001 — the link is shown to the inviter anyway
            logger.exception("an invitation couldn't be mailed")
            return False

    async def revoke_invite(self, tenant_id: str, invite_id: str) -> TenantInvite:
        result = await self.session.execute(
            select(TenantInvite).where(
                TenantInvite.id == invite_id,
                TenantInvite.tenant_id == tenant_id,
            )
        )
        invite = result.scalar_one_or_none()
        if invite is None:
            raise TeamError("Invite not found.", status_code=404)
        if invite.status != INVITE_PENDING:
            raise TeamError("Invite is no longer pending.")
        if not await self._take(invite, INVITE_REVOKED):
            raise TeamError("Invite is no longer pending.")
        logger.info("invite %s revoked (tenant %s)", invite_id, tenant_id)
        return invite

    async def _take(self, invite: TenantInvite, status: str) -> bool:
        """End a pending invitation. Of two who do it at the same moment only one gets ``True``. An
        error later in the same transaction gives it back."""
        taken = await self.session.execute(
            update(TenantInvite)
            .where(TenantInvite.id == invite.id, TenantInvite.status == INVITE_PENDING)
            .values(status=status)
            .execution_options(synchronize_session=False)
        )
        if not taken.rowcount:
            return False
        await self.session.refresh(invite)
        return True

    async def peek_invite(self, raw_token: str) -> TenantInvite | None:
        """Resolve a redeemable invite by raw token (for the accept page's
        pre-fill). Returns None if unknown/expired/used."""
        result = await self.session.execute(
            select(TenantInvite).where(TenantInvite.token_hash == _hash_token(raw_token))
        )
        invite = result.scalar_one_or_none()
        if invite is None or not invite.is_redeemable():
            return None
        return invite

    async def invitation_for(self, tenant_id: str, email: str) -> TenantInvite | None:
        """One that somebody who comes another way uses up by coming. One for an owner needs its link."""
        for invite in await self.session.scalars(
            select(TenantInvite).where(
                TenantInvite.tenant_id == tenant_id, TenantInvite.email == email,
                TenantInvite.status == INVITE_PENDING, TenantInvite.role.in_(INVITABLE_ROLES),
            )
        ):
            if invite.is_redeemable() and await self._take(invite, INVITE_ACCEPTED):
                return invite
        return None

    async def accept_invite(
        self, raw_token: str, full_name: str, password: str
    ) -> AdminUser:
        """Redeem an invite: create the teammate's account in the tenant with the
        invited role, and mark the invite accepted (single use). Somebody who was removed
        from this tenant gets their account back, and nothing from before works in it."""
        result = await self.session.execute(
            select(TenantInvite).where(TenantInvite.token_hash == _hash_token(raw_token))
        )
        invite = result.scalar_one_or_none()
        if invite is None or not invite.is_redeemable():
            raise InviteNotFound(INVITE_GONE, status_code=404)

        # Reject if a login already exists for the email (unique constraint).
        admin = await self.auth.get_admin_by_email(invite.email)
        if self.auth.is_reserved_email(invite.email) or (
            admin is not None
            and (
                admin.is_active
                or admin.tenant_id != invite.tenant_id
                or admin.role == ROLE_PLATFORM_ADMIN
            )
        ):
            raise TeamError("An account already exists for this email.", status_code=409)

        try:
            self.auth.validate_password(password)
        except ValueError as exc:
            raise TeamError(str(exc), status_code=422) from exc

        if not await self._take(invite, INVITE_ACCEPTED):
            raise InviteNotFound(INVITE_GONE, status_code=404)
        if admin is None:
            admin = AdminUser(tenant_id=invite.tenant_id, email=invite.email)
            self.session.add(admin)
        else:
            for kind in (KIND_API, KIND_MCP):
                await ApiTokenService(self.session, kind).revoke_all(admin)
        admin.full_name = full_name.strip() or invite.email
        # The new hash ends the sign-ins from before, too.
        admin.password_hash = self.auth.hash_password(password)
        admin.has_password = True
        admin.role = invite.role
        admin.is_active = True
        try:
            await self.session.flush()
        except IntegrityError as exc:
            await self.session.rollback()
            raise TeamError("An account already exists for this email.", status_code=409) from exc

        await set_as_invited(self.session, admin, invite)
        record(self.session, admin, "team.join", admin.email, admin.role)
        invite.accepted_admin_id = admin.id
        invite.accepted_at = datetime.now(UTC)
        # Joining signs them in.
        await self.auth.touch_last_login(admin)
        logger.info(
            "invite %s accepted: admin %s joined tenant %s", invite.id, admin.id, invite.tenant_id
        )
        return await self.auth.get_admin_by_id(admin.id)

    # ── Members ──────────────────────────────────────────────────────────
    async def change_role(self, tenant_id: str, member_id: str, role: str) -> AdminUser:
        role = (role or "").strip().lower()
        if role not in GIVABLE_ROLES:
            raise TeamError("Role must be 'owner', 'admin' or 'member'.")
        await one_at_a_time(self.session, tenant_id)
        member = await self.member(tenant_id, member_id)
        if not member.is_active:
            raise TeamError("Member not found.", status_code=404)
        if member.role == ROLE_PLATFORM_ADMIN:
            raise TeamError("Platform staff roles are managed separately.", status_code=403)
        stops_owning = member.role == ROLE_OWNER and role != ROLE_OWNER
        if stops_owning and await self._active_owner_count(tenant_id) <= 1:
            raise TeamError(LAST_OWNER)
        member.role = role
        if role != ROLE_MEMBER:
            await set_reach(self.session, member, everything=True)
        await self.session.flush()
        logger.info("member %s role changed to %s (tenant %s)", member_id, role, tenant_id)
        return member

    async def remove_member(
        self, tenant_id: str, member_id: str, acting_admin: AdminUser
    ) -> AdminUser:
        await one_at_a_time(self.session, tenant_id)
        member = await self.member(tenant_id, member_id)
        if member.id == acting_admin.id:
            raise TeamError("You cannot remove yourself.")
        if member.role == ROLE_PLATFORM_ADMIN:
            raise TeamError("Platform staff are managed separately.", status_code=403)
        if member.role == ROLE_OWNER and await self._active_owner_count(tenant_id) <= 1:
            raise TeamError(LAST_OWNER)
        # Deactivate rather than delete — preserves audit trail + resource authorship.
        member.is_active = False
        # So that they don't work again if the person comes back.
        await ApiTokenService(self.session, KIND_MCP).revoke_all(member)
        await self.session.flush()
        logger.info("member %s deactivated (tenant %s)", member_id, tenant_id)
        return member
