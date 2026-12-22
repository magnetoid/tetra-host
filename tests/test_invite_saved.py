"""An invite works as soon as it is answered.

The request's own session is committed only after the response has gone out, so a link used right
away could find no invite. The route saves it before answering.
"""

from sqlalchemy import func, select

from app.db.session import get_db_session, session_scope
from app.models import TenantInvite
from tests.plugin_people import seed_people


def test_an_invite_is_saved_before_it_is_answered(client):
    people = seed_people(client)
    seen: list[int] = []

    async def watched():
        async with session_scope() as session:
            yield session
            # The answer may already be on its way: what another request would find now.
            async with session_scope() as other:
                seen.append(await other.scalar(select(func.count()).select_from(TenantInvite)))

    client.app.dependency_overrides[get_db_session] = watched
    try:
        made = client.post(
            "/api/v1/team/invites",
            headers=people.owner,
            json={"email": "new@acme.example", "role": "member"},
        )
    finally:
        client.app.dependency_overrides.pop(get_db_session, None)
    assert made.status_code == 200, made.text
    assert seen and seen[-1] == 1
