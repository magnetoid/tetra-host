"""The record of who changed what.

An event goes into the caller's transaction, so a change that fails leaves none. Never put a
secret value in ``details``: TXT records, variables and passwords are named, not quoted.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminUser
from app.models.audit import AuditEvent

_LONGEST_TARGET = 255
_LONGEST_DETAILS = 500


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
