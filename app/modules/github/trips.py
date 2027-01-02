"""Going to GitHub and coming back.

Whoever comes back must be who went: otherwise somebody could send a person a link that connects a
stranger's GitHub account to that person's team. So a trip is good once, for ten minutes, and only
for the person, team and sign-in that began it.
"""

import hashlib
from dataclasses import dataclass
from datetime import timedelta
from secrets import token_urlsafe

from sqlalchemy import select, update

from app.db import session_scope
from app.models import AdminUser
from app.models.github import GitHubTrip
from app.services.refusals import Refused
from app.services.secrets import encrypt
from app.times import utc_now

LASTS = timedelta(minutes=10)
NO_LONGER = "This trip to GitHub can't be used any more. Start again."


@dataclass(frozen=True, slots=True)
class Traveller:
    """A person in their team, in the sign-in they have right now."""

    person: AdminUser
    sign_in: str  # A hash of it.

    @classmethod
    def of(cls, person: AdminUser, authorization: str) -> "Traveller":
        return cls(person, _hash(authorization))


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


async def begin(
    kind: str, who: Traveller, *, verifier: str = "", back_to: str = "", replaces: bool = False
) -> str:
    """What GitHub is given and brings back."""
    state = token_urlsafe(32)
    async with session_scope() as session:
        session.add(GitHubTrip(
            state_hash=_hash(state), kind=kind, person_id=who.person.id, tenant_id=who.person.tenant_id or "",
            sign_in_hash=who.sign_in, replaces=replaces, verifier_enc=encrypt(verifier) if verifier else "",
            back_to=back_to, expires_at=utc_now() + LASTS,
        ))
    return state


async def end(kind: str, who: Traveller, state: str) -> GitHubTrip:
    """Uses it up, and saves that before anybody asks GitHub. Why it isn't good is never said."""
    now = utc_now()
    async with session_scope() as session:
        used = await session.execute(
            update(GitHubTrip).where(
                GitHubTrip.state_hash == _hash(state), GitHubTrip.kind == kind,
                GitHubTrip.person_id == who.person.id, GitHubTrip.tenant_id == (who.person.tenant_id or ""),
                GitHubTrip.sign_in_hash == who.sign_in, GitHubTrip.used_at.is_(None), GitHubTrip.expires_at > now,
            ).values(used_at=now).execution_options(synchronize_session=False)
        )
        if used.rowcount != 1:
            raise Refused(NO_LONGER)
        return (await session.scalars(select(GitHubTrip).where(GitHubTrip.state_hash == _hash(state)))).one()
