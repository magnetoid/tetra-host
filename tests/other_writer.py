"""Somebody else who saves something meanwhile. Called while Docker or an address is waited for: SQLite has
one writer, so this fails after 5 seconds when the code that waits has a write open."""

from uuid import uuid4

from app.db import session_scope
from app.models import Tenant


async def somebody_else_saves() -> None:
    async with session_scope() as session:
        session.add(Tenant(name="Somebody else", slug=f"else-{uuid4().hex[:8]}"))
