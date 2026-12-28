"""Connections of AI apps that a person let in by signing in (OAuth 2.1).

A connection is a key like those made by hand (``ApiToken`` of the kind ``mcp``), but nobody ever
sees its secret. The app gets a code, changes it for an access token that lasts an hour and a
refresh token that works once, and gets a new pair for each refresh token.

``session_scope`` rolls back when an exception leaves it. Whatever ends a connection because of a
refusal is therefore committed here, before the refusal.
"""

import hashlib
import re
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from datetime import datetime, timedelta
from hmac import compare_digest
from secrets import token_urlsafe
from typing import Literal

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ai_app_person
from app.config import get_settings
from app.db import session_scope
from app.models import AdminUser, AiAppCode, AiAppToken, ApiToken
from app.models.admin import ROLE_PLATFORM_ADMIN
from app.models.ai_app import ACCESS, REFRESH
from app.models.api_token import KIND_MCP
from app.modules.mcp.service import LONGEST_NAME, allowed
from app.services.api_tokens import (
    USE_NOTED_EVERY,
    ApiTokenService,
    has_expired,
    hash_token,
)
from app.services.audit import record
from app.services.plugin_state import PluginStateService
from app.times import aware, utc_now

LOOKS, CHANGES = "tetra:read", "tetra:write"
ACCESS_TOKEN = "tetra_access_"

_CODE_LASTS = timedelta(seconds=60)
_ACCESS_LASTS = timedelta(hours=1)
_UNUSED_LASTS = timedelta(days=90)
_LONGEST = timedelta(days=365)
# So long an app may ask again with a refresh token whose answer it never got.
_ANSWER_MAY_BE_LOST = timedelta(seconds=60)
_CODES_KEPT = timedelta(days=1)

_VERIFIER = re.compile(r"[A-Za-z0-9._~-]{43,128}")


class InvalidGrant(Exception):
    """The code or token doesn't work, and won't. The app has to ask the person again."""


class Paused(Exception):
    """AI apps are off or the team is stopped for now. The connection stays."""


@dataclass(frozen=True)
class Tokens:
    access: str
    refresh: str
    scope: str
    expires_in: int = int(_ACCESS_LASTS.total_seconds())


def end_after_use(row: ApiToken, now: datetime) -> datetime:
    """When a connection used at ``now`` ends: 90 days later, but no more than a year in all."""
    return min(now + _UNUSED_LASTS, aware(row.created_at) + _LONGEST)


class Connections:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._keys = ApiTokenService(session, KIND_MCP)

    # ── A person says yes ────────────────────────────────────────────────
    async def free_name(self, person: AdminUser, wanted: str) -> str:
        taken = {
            key.name.casefold() for key in await self._keys.list_for_admin(person) if not has_expired(key)
        }
        name, number = wanted, 1
        while name.casefold() in taken:
            number += 1
            end = f" {number}"
            name = wanted[: LONGEST_NAME - len(end)].rstrip() + end
        return name

    async def start(
        self, person: AdminUser, *, client_id: str, name: str, scope: Literal["read", "full"],
        redirect_uri: str, challenge: str,
    ) -> str:
        """The code for a new connection, which ends with the code if the app never fetches it.
        ``name`` comes from ``AiAppService.unused_name``."""
        made = await self._keys.create(admin=person, name=name, scope=scope)
        ends = utc_now() + _CODE_LASTS
        made.row.client_id, made.row.expires_at = client_id, ends
        # Nobody gets this secret: only the tokens open the connection.
        made.row.prefix = ""
        code = f"tetra_code_{token_urlsafe(32)}"
        self._session.add(AiAppCode(
            code_hash=hash_token(code), connection_id=made.row.id, redirect_uri=redirect_uri,
            challenge=challenge, expires_at=ends,
        ))
        await self._session.flush()
        return code

    # ── The app comes back ───────────────────────────────────────────────
    async def redeem(
        self, code: str, *, client_id: str, redirect_uri: str | None, verifier: str
    ) -> Tokens:
        """``redirect_uri`` is None when the app didn't send it, which OAuth 2.1 allows."""
        row = await self._session.scalar(select(AiAppCode).where(AiAppCode.code_hash == hash_token(code)))
        if row is None:
            raise InvalidGrant
        if row.used_at is not None:
            raise await self._ended(row.connection_id)
        key = await self._open(row.connection_id, client_id)
        if redirect_uri not in (None, row.redirect_uri) or not _proves(verifier, row.challenge):
            raise InvalidGrant
        now = utc_now()
        if aware(row.expires_at) < now:
            raise InvalidGrant
        scope = await self._scope(key)
        if not await self._use(AiAppCode, row.id, now):
            raise await self._ended(row.connection_id)
        key.expires_at = end_after_use(key, now)
        return await self._pair(key, scope, now)

    async def refresh(self, token: str, *, client_id: str) -> Tokens:
        row = await self._token(token, REFRESH)
        if row is None:
            raise InvalidGrant
        key = await self._open(row.connection_id, client_id)
        if row.replaced:
            raise InvalidGrant
        scope, now = await self._scope(key), utc_now()
        if not await self._use(AiAppToken, row.id, now):
            await self._take_back_lost_pair(row, now)
        return await self._pair(key, scope, now, came_from=row.id)

    async def _take_back_lost_pair(self, row: AiAppToken, now: datetime) -> None:
        """A refresh token came again. Either the app never got the answer, or somebody stole it.
        Nobody has used the pair of a lost answer, and the app asks again at once."""
        # What was read before the write may be old. The lock is for Postgres; in SQLite the write
        # that just failed holds everybody else back already.
        await self._session.refresh(row, with_for_update=True)
        if row.replaced:
            raise InvalidGrant
        if row.used_at is None or now - aware(row.used_at) > _ANSWER_MAY_BE_LOST:
            raise await self._ended(row.connection_id)
        given = (AiAppToken.came_from == row.id, AiAppToken.replaced.is_(False))
        await self._session.execute(
            update(AiAppToken).where(*given, AiAppToken.used_at.is_(None)).values(replaced=True)
            .execution_options(synchronize_session=False)
        )
        if await self._session.scalar(select(AiAppToken.id).where(*given).limit(1)):
            raise await self._ended(row.connection_id)

    async def by_access(self, token: str) -> ApiToken | None:
        """The connection that an access token opens. Notes that it was used."""
        row, now = await self._token(token, ACCESS), utc_now()
        if row is None or row.replaced or row.expires_at is None or aware(row.expires_at) < now:
            return None
        key = await self._keys.valid(row.connection_id)
        if key is None or await ai_app_person(self._session, key) is None:
            return None
        first = row.used_at is None
        if first and not await self._use(AiAppToken, row.id, now):
            await self._session.refresh(row)
            if row.replaced:
                await self._session.commit()
                return None
        # Saved at once, and not at every use, as in ``ApiTokenService.authenticate``.
        if first or key.last_used_at is None or now - aware(key.last_used_at) > USE_NOTED_EVERY:
            key.last_used_at, key.expires_at = now, end_after_use(key, now)
            await self._session.commit()
        return key

    async def end(self, token: str, *, client_id: str) -> None:
        """The app itself says that it is done."""
        row = await self._session.scalar(select(AiAppToken).where(AiAppToken.token_hash == hash_token(token)))
        key = await self._keys.valid(row.connection_id) if row else None
        if key is not None and key.client_id == client_id:
            key.revoked = True
            await self._note(key, "mcp.disconnect", "by the app")
            await self._session.flush()

    # ── Parts ────────────────────────────────────────────────────────────
    async def _token(self, token: str, kind: str) -> AiAppToken | None:
        return await self._session.scalar(
            select(AiAppToken).where(AiAppToken.token_hash == hash_token(token), AiAppToken.kind == kind)
        )

    async def _open(self, connection_id: str, client_id: str) -> ApiToken:
        """The connection, if it is this app's and lives. Paused is decided here, before anything
        is written, so the code or token still works afterwards."""
        key = await self._keys.valid(connection_id)
        person = await ai_app_person(self._session, key)
        if key is None or person is None or not client_id or key.client_id != client_id:
            raise InvalidGrant
        if not await PluginStateService(self._session, get_settings()).is_on("mcp", key.tenant_id):
            raise Paused
        if person.role != ROLE_PLATFORM_ADMIN and not (person.tenant and person.tenant.is_active):
            raise Paused
        return key

    async def _scope(self, key: ApiToken) -> str:
        may = await allowed(self._session, key.scope, key.tenant_id)
        return f"{LOOKS} {CHANGES}" if may == "full" else LOOKS

    async def _use(self, model: type[AiAppCode] | type[AiAppToken], row_id: str, now: datetime) -> bool:
        """Marks it as used. Of several at the same moment, one gets True."""
        unused = [model.id == row_id, model.used_at.is_(None)]
        if model is AiAppToken:
            unused.append(AiAppToken.replaced.is_(False))
        done = await self._session.execute(
            update(model).where(*unused).values(used_at=now).execution_options(synchronize_session=False)
        )
        return done.rowcount == 1

    async def _pair(self, key: ApiToken, scope: str, now: datetime, came_from: str = "") -> Tokens:
        tokens = Tokens(
            access=f"{ACCESS_TOKEN}{token_urlsafe(32)}", refresh=f"tetra_refresh_{token_urlsafe(32)}",
            scope=scope,
        )
        for kind, secret, ends in (
            (ACCESS, tokens.access, now + _ACCESS_LASTS), (REFRESH, tokens.refresh, None),
        ):
            self._session.add(AiAppToken(
                connection_id=key.id, kind=kind, token_hash=hash_token(secret), came_from=came_from,
                created_at=now, expires_at=ends,
            ))
        await self._session.flush()
        return tokens

    async def _ended(self, connection_id: str) -> InvalidGrant:
        """Somebody else has what only the app should have, so the connection ends for both."""
        ended = await self._session.execute(
            update(ApiToken).where(ApiToken.id == connection_id, ApiToken.revoked.is_(False))
            .values(revoked=True).execution_options(synchronize_session=False)
        )
        if ended.rowcount == 1:
            key = await self._session.get(ApiToken, connection_id)
            await self._note(key, "mcp.ended", "An old code or token was used again")
        await self._session.commit()
        return InvalidGrant()

    async def _note(self, key: ApiToken | None, action: str, details: str) -> None:
        """In Activity, because the connection is gone from the list."""
        person = await ai_app_person(self._session, key)
        if key is not None and person is not None:
            record(self._session, person, action, key.name, details)


def _proves(verifier: str, challenge: str) -> bool:
    if not _VERIFIER.fullmatch(verifier):
        return False
    made = urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    return compare_digest(made, challenge.encode())


async def tidy(now: datetime) -> None:
    """Deletes what can't be used any more, also of a connection that ran out. The connections
    themselves stay, for the audit log's sake, but one whose code nobody fetched isn't shown any
    longer."""
    async with session_scope() as session:
        # Known by the code, not by missing tokens: those of a connection that ran out are deleted below.
        never_fetched = select(AiAppCode.connection_id).where(AiAppCode.used_at.is_(None))
        await session.execute(
            update(ApiToken)
            .where(
                ApiToken.kind == KIND_MCP, ApiToken.client_id != "", ApiToken.revoked.is_(False),
                ApiToken.expires_at < now, ApiToken.id.in_(never_fetched),
            )
            .values(revoked=True).execution_options(synchronize_session=False)
        )
        ended = select(ApiToken.id).where(
            ApiToken.kind == KIND_MCP, or_(ApiToken.revoked.is_(True), ApiToken.expires_at < now)
        )
        for old in (
            delete(AiAppCode).where(
                or_(AiAppCode.expires_at < now - _CODES_KEPT, AiAppCode.connection_id.in_(ended))
            ),
            delete(AiAppToken).where(
                or_(AiAppToken.expires_at < now, AiAppToken.connection_id.in_(ended))
            ),
        ):
            await session.execute(old.execution_options(synchronize_session=False))
