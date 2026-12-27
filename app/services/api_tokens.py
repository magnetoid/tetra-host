"""Personal API token lifecycle — create / list / revoke / authenticate.

Tokens are ``tetra_<random>`` bearer secrets. Only a SHA-256 hash is persisted
(``ApiToken.token_hash``); the plaintext is returned to the caller exactly once
at creation and never stored. Authentication is a single indexed lookup by hash
that also enforces revocation + expiry and records ``last_used_at``.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser, ApiToken
from app.models.api_token import KIND_API, utc_now

TOKEN_PREFIX = "tetra_"
SCOPES = ("read", "full")
# Bytes of entropy in the random part (token_urlsafe → ~1.3 chars/byte).
_TOKEN_ENTROPY_BYTES = 32
USE_NOTED_EVERY = timedelta(minutes=1)
# Length of the non-secret display prefix stored/shown (e.g. "tetra_a1b2c3d4").
_DISPLAY_PREFIX_LEN = len(TOKEN_PREFIX) + 8


def looks_like_personal_token(token: str) -> bool:
    return token.startswith(TOKEN_PREFIX)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass
class CreatedToken:
    """The one-time reveal returned from :meth:`ApiTokenService.create`."""

    row: ApiToken
    secret: str  # full plaintext — shown once, never persisted


def as_utc(time: datetime) -> datetime:
    """Stored naive (SQLite) → assume UTC so comparisons are tz-aware."""
    return time if time.tzinfo else time.replace(tzinfo=UTC)


def has_expired(row: ApiToken) -> bool:
    return row.expires_at is not None and as_utc(row.expires_at) < utc_now()


class ApiTokenService:
    """Keys of one ``kind``. Those of the other kind don't exist for it."""

    def __init__(self, session: AsyncSession, kind: str = KIND_API) -> None:
        self._session = session
        self._kind = kind

    async def create(
        self,
        *,
        admin: AdminUser,
        name: str,
        scope: str = "full",
        expires_in_days: int | None = None,
    ) -> CreatedToken:
        """Mint a new token for ``admin``. Returns the row + the one-time secret."""
        if scope not in SCOPES:
            raise ValueError(f"Unknown scope: {scope}")
        secret = f"{TOKEN_PREFIX}{token_urlsafe(_TOKEN_ENTROPY_BYTES)}"
        expires_at: datetime | None = None
        if expires_in_days and expires_in_days > 0:
            expires_at = utc_now() + timedelta(days=expires_in_days)
        row = ApiToken(
            tenant_id=admin.tenant_id,
            admin_user_id=admin.id,
            name=(name or "").strip()[:120] or "token",
            scope=scope,
            kind=self._kind,
            prefix=secret[:_DISPLAY_PREFIX_LEN],
            token_hash=hash_token(secret),
            expires_at=expires_at,
        )
        self._session.add(row)
        await self._session.flush()
        return CreatedToken(row=row, secret=secret)

    async def list_for_admin(self, admin: AdminUser) -> list[ApiToken]:
        """All non-revoked tokens for this admin, newest first."""
        result = await self._session.scalars(
            select(ApiToken)
            .where(
                ApiToken.admin_user_id == admin.id,
                ApiToken.kind == self._kind,
                ApiToken.revoked == False,  # noqa: E712 — SQL boolean, not Python identity
            )
            .order_by(ApiToken.created_at.desc())
        )
        return list(result.all())

    async def revoke(self, admin: AdminUser, token_id: str) -> ApiToken | None:
        """Revoke one of the admin's own tokens, also one that ran out. None if not found/owned."""
        row = await self._session.get(ApiToken, token_id)
        if (
            row is None or row.kind != self._kind or row.revoked
            or row.admin_user_id != admin.id
        ):
            return None
        row.revoked = True
        await self._session.flush()
        return row

    async def revoke_all(self, admin: AdminUser) -> int:
        """Every token of this kind that the person has. Returns how many still worked."""
        working = (await self.count_by_person(admin.tenant_id)).get(admin.id, 0)
        await self._session.execute(
            update(ApiToken)
            .where(ApiToken.admin_user_id == admin.id, ApiToken.kind == self._kind)
            .values(revoked=True)
        )
        return working

    async def count_by_person(self, tenant_id: str) -> dict[str, int]:
        """How many tokens that work each person of a team has, by the person's id."""
        rows = await self._session.execute(
            select(ApiToken.admin_user_id, func.count())
            .where(
                ApiToken.tenant_id == tenant_id,
                ApiToken.kind == self._kind,
                ApiToken.revoked.is_(False),
                or_(ApiToken.expires_at.is_(None), ApiToken.expires_at > utc_now()),
            )
            .group_by(ApiToken.admin_user_id)
        )
        return {person: count for person, count in rows}

    async def authenticate(self, token: str) -> ApiToken | None:
        """Resolve a bearer token to its ``ApiToken`` row, or None if invalid.

        Enforces revocation + expiry and records ``last_used_at`` (best-effort).
        The caller reads ``admin_user_id`` and ``scope`` off the returned row.
        """
        row = await self._session.scalar(
            select(ApiToken).where(
                ApiToken.token_hash == hash_token(token), ApiToken.kind == self._kind
            )
        )
        if row is None or row.revoked or has_expired(row):
            return None
        # Not at every use, and saved at once: SQLite lets one session write at a time, and this
        # one stays open for as long as the request takes.
        if row.last_used_at is None or utc_now() - as_utc(row.last_used_at) > USE_NOTED_EVERY:
            row.last_used_at = utc_now()
            await self._session.commit()
        return row

    async def valid(self, token_id: str) -> ApiToken | None:
        """The token with this id while it still works. For callers that have checked its secret."""
        row = await self._session.get(ApiToken, token_id)
        if row is None or row.kind != self._kind or row.revoked or has_expired(row):
            return None
        return row
