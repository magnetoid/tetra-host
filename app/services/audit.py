"""The record of who changed what.

An event goes into the caller's transaction, so a change that fails leaves none. Never put a
secret value in ``details``: TXT records, variables and passwords are named, not quoted.
"""

from datetime import datetime, timedelta

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models import AdminUser
from app.models.audit import AuditEvent

_LONGEST_TARGET = 255
_LONGEST_DETAILS = 500
# How long it is kept where somebody signed in from.
_ADDRESSES_ARE_KEPT = timedelta(days=90)


def record(
    session: AsyncSession, admin: AdminUser, action: str, target: str, details: str = "",
    *, account: str | None = None,
) -> None:
    """``account``: the id of the one it is about, when a platform admin works in one that isn't
    their own. Its people then see it."""
    session.add(
        AuditEvent(
            tenant_id=account or admin.tenant_id, actor_email=admin.email, action=action,
            target=target[:_LONGEST_TARGET], details=details[:_LONGEST_DETAILS],
        )
    )


async def forget_addresses(now: datetime) -> int:
    """Events of signing in (``auth.``) say where from only while that is of use. How many forgot it now."""
    async with session_scope() as session:
        done = await session.execute(
            update(AuditEvent)
            .where(
                AuditEvent.action.startswith("auth.", autoescape=True),
                AuditEvent.created_at < now - _ADDRESSES_ARE_KEPT, AuditEvent.details != "",
            )
            .values(details="")
            .execution_options(synchronize_session=False)
        )
        return done.rowcount
