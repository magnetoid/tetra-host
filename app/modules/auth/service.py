import asyncio
import hashlib
import json
import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from passlib.context import CryptContext
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import Settings, get_settings
from app.db import session_scope
from app.models import AdminUser, PasswordReset, Tenant
from app.models.admin import ROLE_OWNER, ROLE_PLATFORM_ADMIN
from app.models.api_token import KIND_API, KIND_MCP
from app.models.tenant import TENANT_ACTIVE, TENANT_PENDING
from app.services import mail_texts, totp
from app.services.api_tokens import ApiTokenService
from app.services.audit import record
from app.services.outbox import Outbox, console_link
from app.services.refusals import Refused
from app.services.sign_in_limits import SignInLimits, WrongSecret

logger = logging.getLogger(__name__)

pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")
# Checked when there is no account, so that the time an answer takes doesn't tell.
_NOBODYS_HASH = pwd_context.hash("nobody has this password")
WRONG_CODE = "That code is wrong or was used already. Wait for the next one and try again."


# A link for a new password works this long, and so many are made for one person in an hour.
LINK_WORKS = timedelta(hours=1)
LINKS_AN_HOUR = 3


# Kept here while they run, or Python may drop them half-way.
_writing: set[asyncio.Task] = set()


class CodeNeeded(Exception):
    """The password was right, and the account also asks for a code."""


class LinkGone(Refused):
    """The link for a new password was used, ran out, or never was."""

    def __init__(self) -> None:
        super().__init__("This link doesn't work any more. Ask for a new one.")


def _hash_of(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _write_blocked(email: str, details: str) -> None:
    """Somebody was wrong too often. Written only for an address that has an account, and after the
    answer, so that neither the log nor the time it takes tells which addresses those are."""
    try:
        async with session_scope() as session:
            admin = await AuthService(session).get_admin_by_email(email)
            if admin is not None:
                record(session, admin, "auth.sign_in_blocked", admin.email, details)
    except Exception:  # noqa: BLE001 — nobody waits for it
        logger.exception("a blocked sign-in couldn't be written to the audit log")


class AuthService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def normalize_email(email: str) -> str:
        return email.strip().lower()

    @staticmethod
    def normalize_slug(value: str) -> str:
        cleaned = "-".join(part for part in value.strip().lower().replace("_", "-").split("-") if part)
        return cleaned or "default"

    def is_reserved_email(self, email: str) -> bool:
        """The address of the platform's admin. Whoever holds it on a panel without a platform
        admin gets that role at the next start, so no customer may take it."""
        return self.normalize_email(email) == self.normalize_email(get_settings().admin_bootstrap_email)

    def hash_password(self, password: str) -> str:
        return pwd_context.hash(password)

    def verify_password(self, password: str, password_hash: str) -> bool:
        return pwd_context.verify(password, password_hash)

    async def get_admin_by_id(self, admin_id: str) -> AdminUser | None:
        result = await self.session.execute(
            select(AdminUser).options(selectinload(AdminUser.tenant)).where(AdminUser.id == admin_id)
        )
        return result.scalar_one_or_none()

    async def get_admin_by_email(self, email: str) -> AdminUser | None:
        result = await self.session.execute(
            select(AdminUser)
            .options(selectinload(AdminUser.tenant))
            .where(AdminUser.email == self.normalize_email(email))
        )
        return result.scalar_one_or_none()

    async def get_tenant_by_slug(self, slug: str) -> Tenant | None:
        result = await self.session.execute(select(Tenant).where(Tenant.slug == self.normalize_slug(slug)))
        return result.scalar_one_or_none()

    async def ensure_default_tenant(self) -> Tenant:
        tenant = await self.get_tenant_by_slug("default")
        if tenant is not None:
            return tenant

        tenant = Tenant(name="Default Tenant", slug="default", status=TENANT_ACTIVE, is_platform_scope=True)
        self.session.add(tenant)
        await self.session.flush()
        return tenant

    async def authenticate(self, email: str, password: str) -> AdminUser | None:
        admin = await self.get_admin_by_email(email)
        usable = admin is not None and admin.is_active
        right = self.verify_password(password, admin.password_hash if usable else _NOBODYS_HASH)
        return admin if usable and right else None

    async def sign_in(self, email: str, password: str, code: str, limits: SignInLimits) -> AdminUser:
        """The one way to sign in with a password. Raises WrongSecret, CodeNeeded or
        TooManyAttempts."""
        account = self.normalize_email(email)
        async with self._attempt(account, limits):
            admin = await self.authenticate(email, password)
            if admin is None:
                raise WrongSecret("Invalid credentials.")
            if admin.totp_enabled:
                if not code.strip():
                    raise CodeNeeded
                async with limits.code(account):
                    if not await self.verify_totp_login(admin, code):
                        raise WrongSecret(WRONG_CODE)
        await self.touch_last_login(admin)
        self.signed_in(admin, "password and code" if admin.totp_enabled else "password", limits.address)
        return admin

    def signed_in(self, admin: AdminUser, how: str, address: str) -> None:
        record(self.session, admin, "auth.sign_in", admin.email, f"{how}, {address}")

    def signed_out(self, admin: AdminUser, address: str) -> None:
        record(self.session, admin, "auth.sign_out", admin.email, address)

    @asynccontextmanager
    async def _attempt(self, email: str, limits: SignInLimits) -> AsyncIterator[None]:
        """Around the check of a password. The wrong one after which no more are taken leaves an event."""
        try:
            async with limits.attempt(email):
                yield
        except WrongSecret as exc:
            if limits.used_up:
                what = "wrong codes" if str(exc) == WRONG_CODE else "wrong passwords"
                task = asyncio.create_task(_write_blocked(email, f"{what}, {limits.address}"))
                _writing.add(task)
                task.add_done_callback(_writing.discard)
            raise

    async def _confirm(
        self, admin: AdminUser, password: str, limits: SignInLimits, otherwise: str
    ) -> None:
        """The person signed in enters their password once more, before something that matters."""
        async with self._attempt(admin.email, limits):
            if not self.verify_password(password, admin.password_hash):
                raise WrongSecret(otherwise)

    async def touch_last_login(self, admin: AdminUser) -> None:
        admin.last_login_at = datetime.now(UTC)
        await self.session.flush()

    # --- Optional TOTP two-factor auth --------------------------------------
    #
    # Every method below is a no-op for accounts that never opt in: enforcement
    # keys off ``admin.totp_enabled``, which defaults False, so the login paths
    # only ever call :meth:`verify_totp_login` when a user has switched it on.

    async def setup_totp(self, admin: AdminUser) -> tuple[str, str]:
        """Provision a fresh (pending) TOTP secret and return (secret, otpauth_uri).

        Refuses if 2FA is already enabled — the caller must disable first, so an
        in-use secret is never silently replaced. The secret is stored but not
        active until :meth:`enable_totp` verifies a code.
        """
        if admin.totp_enabled:
            raise ValueError("Two-factor authentication is already enabled.")
        secret = totp.generate_secret()
        admin.totp_secret = secret
        admin.totp_last_step = None
        await self.session.flush()
        return secret, totp.provisioning_uri(secret, admin.email)

    async def enable_totp(self, admin: AdminUser, code: str) -> list[str]:
        """Activate 2FA after verifying a code against the pending secret.

        Returns the one-time backup codes (shown once). Raises ValueError if
        setup wasn't run or the code is wrong.
        """
        if admin.totp_enabled:
            raise ValueError("Two-factor authentication is already enabled.")
        if not admin.totp_secret:
            raise ValueError("Start setup before enabling two-factor authentication.")
        if not await self._use_code(admin, code):
            raise ValueError("That code is incorrect. Check your authenticator app and try again.")
        backup_codes = totp.generate_backup_codes()
        admin.totp_backup_codes = json.dumps([totp.hash_backup_code(c) for c in backup_codes])
        admin.totp_enabled = True
        await self.session.flush()
        logger.info("2fa enabled for admin %s", admin.id)
        await self._tell(admin, "notice.second_step", mail_texts.second_step(datetime.now(UTC), True))
        return backup_codes

    async def disable_totp(self, admin: AdminUser, *, password: str, limits: SignInLimits) -> None:
        """Turn 2FA off after re-verifying the account password. Clears all state."""
        await self._confirm(admin, password, limits, "Password is incorrect.")
        admin.totp_enabled = False
        admin.totp_secret = None
        admin.totp_backup_codes = None
        admin.totp_last_step = None
        await self.session.flush()
        logger.info("2fa disabled for admin %s", admin.id)
        await self._tell(admin, "notice.second_step", mail_texts.second_step(datetime.now(UTC), False))

    async def verify_totp_login(self, admin: AdminUser, code: str) -> bool:
        """Verify a login-time 2FA challenge: a TOTP code, or a one-time backup code.

        Assumes the caller has already confirmed ``admin.totp_enabled``. A spent
        backup code is consumed (removed) on success.
        """
        if not code or not admin.totp_secret:
            return False
        return await self._use_code(admin, code) or await self._consume_backup_code(admin, code)

    async def _use_code(self, admin: AdminUser, code: str) -> bool:
        """Whether a code is right, and no such code or a later one was used before. The database
        decides, so that of two at the same moment one gets through."""
        step = totp.matching_step(admin.totp_secret, code)
        if step is None:
            return False
        used = await self.session.execute(
            update(AdminUser)
            .where(
                AdminUser.id == admin.id,
                or_(AdminUser.totp_last_step.is_(None), AdminUser.totp_last_step < step),
            )
            .values(totp_last_step=step)
        )
        return used.rowcount == 1

    async def _consume_backup_code(self, admin: AdminUser, code: str) -> bool:
        candidate = totp.hash_backup_code(code)
        while admin.totp_backup_codes:
            stored = admin.totp_backup_codes
            try:
                hashes: list[str] = json.loads(stored)
            except (ValueError, TypeError):
                return False
            if candidate not in hashes:
                return False
            hashes.remove(candidate)
            # Only if nobody used one meanwhile, or this one could work twice and theirs come back.
            used = await self.session.execute(
                update(AdminUser)
                .where(AdminUser.id == admin.id, AdminUser.totp_backup_codes == stored)
                .values(totp_backup_codes=json.dumps(hashes))
                .execution_options(synchronize_session=False)
            )
            await self.session.refresh(admin, ["totp_backup_codes"])
            if used.rowcount == 1:
                logger.info("2fa backup code consumed for admin %s (%d left)", admin.id, len(hashes))
                return True
        return False

    @staticmethod
    def validate_password(password: str) -> None:
        """Raise ValueError if password does not meet signup policy (>= 10 chars)."""
        if len(password) < 10:
            raise ValueError("Password must be at least 10 characters long.")

    async def update_profile(
        self, admin: AdminUser, *, full_name: str, email: str, limits: SignInLimits,
        current_password: str = "",
    ) -> AdminUser:
        """Update the admin's own name/email. Another email needs the current password, because
        whoever holds it can sign in. Raises ValueError on a blank name, a wrong password or an
        email already taken by another admin. Returns the reloaded admin."""
        new_name = full_name.strip()
        if not new_name:
            raise ValueError("Name cannot be empty.")
        new_email = self.normalize_email(email)
        if not new_email or "@" not in new_email:
            raise ValueError("A valid email address is required.")
        if new_email != admin.email:
            if not current_password:
                raise ValueError("Enter your current password to change your email.")
            await self._confirm(admin, current_password, limits, "Current password is incorrect.")
            existing = await self.get_admin_by_email(new_email)
            reserved = self.is_reserved_email(new_email) and admin.role != ROLE_PLATFORM_ADMIN
            if reserved or (existing is not None and existing.id != admin.id):
                raise ValueError("That email address is already in use.")
        old_email = admin.email
        # Before the change, so that it says who they were.
        if new_name != admin.full_name:
            record(self.session, admin, "account.update", old_email, "name")
        if new_email != old_email:
            record(self.session, admin, "account.email_change", new_email, f"was {old_email}")
        admin.full_name = new_name
        admin.email = new_email
        try:
            await self.session.flush()
        except IntegrityError:
            await self.session.rollback()
            raise ValueError("That email address is already in use.") from None
        if new_email != old_email:
            await self._end_links(admin)
            # To the old address too: whoever lost the account this way learns of it there.
            text = mail_texts.address_changed(datetime.now(UTC), new_email)
            for address in (old_email, new_email):
                await self._tell(admin, "notice.address", text, to=address)
        return await self.get_admin_by_id(admin.id)

    async def change_password(
        self, admin: AdminUser, *, current_password: str, new_password: str, limits: SignInLimits
    ) -> None:
        """Change the admin's own password after verifying the current one, which ends all their
        sign-ins (`app/services/password_mark.py`). Raises ValueError if the current password is
        wrong or the new one fails policy."""
        await self._confirm(admin, current_password, limits, "Current password is incorrect.")
        self.validate_password(new_password)
        if new_password == current_password:
            raise ValueError("New password must differ from the current one.")
        admin.password_hash = self.hash_password(new_password)
        admin.has_password = True
        await self._end_links(admin)
        record(self.session, admin, "auth.password_change", admin.email, limits.address)
        await self.session.flush()
        await self._tell(
            admin, "notice.password", mail_texts.password_changed(datetime.now(UTC), keys_ended=False)
        )

    async def _end_links(self, admin: AdminUser) -> None:
        """No link for a new password from before works any more: one may lie in a mailbox that
        the person has just moved away from, or was asked for by somebody else."""
        await self.session.execute(
            update(PasswordReset)
            .where(PasswordReset.admin_id == admin.id, PasswordReset.used_at.is_(None))
            .values(used_at=datetime.now(UTC))
            .execution_options(synchronize_session=False)
        )

    async def _tell(self, admin: AdminUser, kind: str, text: tuple[str, str], *, to: str = "") -> None:
        """A notice to a person about their own account. Without a link, so that nobody learns
        to click links in such messages."""
        await Outbox(self.session).tell(kind, to or admin.email, text, tenant_id=admin.tenant_id)

    # --- A forgotten password ------------------------------------------------

    async def forgot(self, email: str) -> None:
        """Mail a link for a new password, if this is the address of a person who signs in with
        one. Says nothing to the caller either way: who has an account here is nobody's business."""
        admin = await self.get_admin_by_email(email)
        if admin is None or not admin.is_active or not admin.has_password:
            return
        box = Outbox(self.session)
        link_start = console_link("/auth/reset")
        if link_start is None or not await box.is_on():
            return
        now = datetime.now(UTC)
        lately = await self.session.scalar(
            select(func.count())
            .select_from(PasswordReset)
            .where(PasswordReset.admin_id == admin.id, PasswordReset.created_at > now - LINK_WORKS)
        )
        if (lately or 0) >= LINKS_AN_HOUR:
            return
        token = secrets.token_urlsafe(32)
        self.session.add(
            PasswordReset(admin_id=admin.id, token_hash=_hash_of(token), expires_at=now + LINK_WORKS, created_at=now)
        )
        # After the #, which browsers keep to themselves: the token reaches no server's log.
        await box.put(
            "reset", admin.email, mail_texts.reset_link(f"{link_start}#{token}"),
            tenant_id=admin.tenant_id, give_up_after=LINK_WORKS,
        )

    async def reset_password(self, token: str, new_password: str) -> AdminUser:
        """Set a new password with a link from ``forgot``. Raises LinkGone, or ValueError for a
        password that won't do (the link then still works)."""
        now = datetime.now(UTC)
        live = (
            PasswordReset.token_hash == _hash_of(token),
            PasswordReset.used_at.is_(None),
            PasswordReset.expires_at > now,
        )
        admin_id = await self.session.scalar(select(PasswordReset.admin_id).where(*live))
        if admin_id is None:
            raise LinkGone
        self.validate_password(new_password)
        # The database decides, so that of two at the same moment one gets through.
        taken = await self.session.execute(
            update(PasswordReset).where(*live).values(used_at=now).execution_options(synchronize_session=False)
        )
        if taken.rowcount != 1:
            raise LinkGone
        admin = await self.get_admin_by_id(admin_id)
        if admin is None or not admin.is_active or not admin.has_password:
            raise LinkGone
        admin.password_hash = self.hash_password(new_password)
        await self._end_links(admin)
        # Whoever read the mailbox may have made keys before: a new password alone leaves those.
        for kind in (KIND_API, KIND_MCP):
            await ApiTokenService(self.session, kind).revoke_all(admin)
        record(self.session, admin, "auth.password_reset", admin.email)
        await self.session.flush()
        await self._tell(admin, "notice.password", mail_texts.password_changed(now, keys_ended=True))
        return admin

    async def _unique_slug(self, base: str) -> str:
        """Return a slug derived from base that is not already taken."""
        slug = self.normalize_slug(base)
        candidate = slug
        counter = 2
        # `default` is the platform's own team, also where it doesn't exist yet.
        while candidate == "default" or await self.get_tenant_by_slug(candidate) is not None:
            candidate = f"{slug}-{counter}"
            counter += 1
        return candidate

    async def _add_pending_tenant(self, org_name: str, plan_id: str | None, signup_ip: str | None) -> Tenant:
        """Somebody else may take the free slug before this one is saved. Then the next free one is asked for."""
        for tries_left in range(4, -1, -1):
            slug = await self._unique_slug(org_name)
            tenant = Tenant(
                name=org_name.strip() or slug,
                slug=slug,
                status=TENANT_PENDING,
                is_platform_scope=False,
                plan_id=plan_id,
                signup_ip=signup_ip,
            )
            try:
                async with self.session.begin_nested():
                    self.session.add(tenant)
                break
            except IntegrityError:
                if not tries_left:
                    raise
        return tenant

    async def signup(
        self,
        email: str,
        password: str,
        org_name: str,
        signup_ip: str | None = None,
    ) -> AdminUser | None:
        """Create a pending tenant + owner admin.

        Returns the created AdminUser on success, or None if the email already
        exists (caller must NOT mint a token in that case).

        Raises ValueError if the password fails the signup policy.
        """
        self.validate_password(password)

        normalized_email = self.normalize_email(email)

        # The configured bootstrap identity is RESERVED. `first_rows.make_sure` runs
        # `UPDATE admin_users SET role='platform_admin' WHERE lower(email)=<bootstrap>`
        # on every start, and `admin_bootstrap_email` has a well-known default. Without
        # this guard, anyone could sign up as that address on a panel that has not seeded
        # it (ADMIN_BOOTSTRAP_PASSWORD unset) and be handed platform_admin on the next
        # restart — `ensure_bootstrap_admin` returns an existing row untouched, so the
        # attacker would keep their own password too.
        #
        # Returns the same None sentinel as a duplicate email: the caller renders a
        # non-distinguishing response, so this does not become an oracle for the
        # platform's admin address.
        if self.is_reserved_email(normalized_email):
            logger.warning("signup refused: attempt to claim the reserved bootstrap admin email")
            return None

        # Changes nothing. On SQLite it makes this one transaction, where a savepoint alone would be
        # kept, and a team without a person with it.
        await self.session.execute(
            update(Tenant).where(Tenant.id.is_(None)).values(name=Tenant.name)
            .execution_options(synchronize_session=False)
        )
        existing = await self.get_admin_by_email(normalized_email)
        if existing is not None:
            # Duplicate email — return None (sentinel) without creating anything.
            return None

        # Resolve the default Free plan (may be None if no plans exist yet).
        from app.modules.plans.service import PlanService  # local import to avoid circular

        plan_service = PlanService(self.session)
        default_plan = await plan_service.get_default()
        plan_id = default_plan.id if default_plan is not None else None

        tenant = await self._add_pending_tenant(org_name, plan_id, signup_ip)

        admin = AdminUser(
            tenant_id=tenant.id,
            email=normalized_email,
            full_name=org_name.strip() or normalized_email,
            password_hash=self.hash_password(password),
            is_active=True,
            role=ROLE_OWNER,
        )
        self.session.add(admin)
        try:
            await self.session.flush()
        except IntegrityError:
            # Concurrent duplicate: roll back the whole unit-of-work (tenant + admin)
            # so no orphan tenant is left behind, then return the same None sentinel
            # as the pre-check duplicate path.
            await self.session.rollback()
            logger.warning("signup rolled back: concurrent duplicate email")
            return None

        logger.info("tenant '%s' signed up (admin %s, plan %s)", tenant.slug, admin.id, plan_id or "none")
        # Reload with relationships populated.
        return await self.get_admin_by_id(admin.id)

    async def _has_platform_admin(self) -> bool:
        found = await self.session.scalar(
            select(AdminUser.id)
            .where(AdminUser.role == ROLE_PLATFORM_ADMIN, AdminUser.is_active.is_(True))
            .limit(1)
        )
        return found is not None

    async def ensure_bootstrap_admin(
        self, settings: Settings, *, beside_others: bool = False
    ) -> AdminUser | None:
        """The platform admin from the settings. At a start they are made only while nobody can
        sign in as one, or the old address and password would come back after the admin changed
        them. ``beside_others`` is for `scripts/bootstrap-admin.sh`, the way back in."""
        if not settings.admin_bootstrap_password:
            return None

        tenant = await self.ensure_default_tenant()
        admin = await self.get_admin_by_email(settings.admin_bootstrap_email)
        if admin is not None:
            if not admin.tenant_id:
                admin.tenant_id = tenant.id
                await self.session.flush()
            return await self.get_admin_by_id(admin.id)
        if not beside_others and await self._has_platform_admin():
            return None

        admin = AdminUser(
            tenant_id=tenant.id,
            email=self.normalize_email(settings.admin_bootstrap_email),
            full_name=settings.admin_bootstrap_name,
            password_hash=self.hash_password(settings.admin_bootstrap_password),
            is_active=True,
            role=ROLE_PLATFORM_ADMIN,
        )
        self.session.add(admin)
        await self.session.flush()
        logger.info("bootstrap admin created (tenant %s)", tenant.id)
        return await self.get_admin_by_id(admin.id)
