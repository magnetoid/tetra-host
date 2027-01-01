"""Where models come from, and the key they are asked with. Teams are never told who that is."""

from dataclasses import dataclass

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AiSource
from app.models.ai import THE_ROW
from app.services.http import ProviderAPIError, request_json
from app.services.openrouter import OPENROUTER_API
from app.services.refusals import Refused
from app.services.secrets import decrypt, encrypt

SERVICE = "OpenRouter"


class KeyRefused(Refused):
    status_code = 422


@dataclass(frozen=True)
class SourceKey:
    """``value`` is empty when what is kept can't be read any more."""

    value: str
    from_server: bool


async def source_key(session: AsyncSession) -> SourceKey | None:
    """What was entered on the page, or else what the server's settings hold."""
    row = await session.get(AiSource, THE_ROW)
    if row is not None:
        return SourceKey(decrypt(row.key_enc), from_server=False)
    from_server = get_settings().openrouter_runtime_key
    return SourceKey(from_server, from_server=True) if from_server else None


async def save_key(session: AsyncSession, http_client: httpx.AsyncClient, typed: str) -> None:
    key = typed.strip()
    if not key:
        raise KeyRefused("Type the key.")
    if not key.isascii() or any(c.isspace() for c in key) or len(key) > 500:
        raise KeyRefused("This doesn't look like a key.")
    await _check(http_client, key)
    row = await session.get(AiSource, THE_ROW)
    if row is None:
        session.add(AiSource(id=THE_ROW, key_enc=encrypt(key)))
    else:
        row.key_enc = encrypt(key)
    await session.flush()


async def _check(http_client: httpx.AsyncClient, key: str) -> None:
    """Asks what the key may do, which costs nothing."""
    try:
        answer = await request_json(
            http_client, service=SERVICE, method="GET", url=f"{OPENROUTER_API}/key",
            headers={"Authorization": f"Bearer {key}"},
        )
    except ProviderAPIError as exc:
        if exc.refused or exc.status_code == 403:
            raise KeyRefused("This key isn't accepted.") from exc
        raise KeyRefused("The key couldn't be checked now. Try again in a minute.", 502) from exc
    about = answer.get("data") if isinstance(answer, dict) else None
    if not isinstance(about, dict):
        raise KeyRefused("The key couldn't be checked now. Try again in a minute.", 502)
    if about.get("is_management_key") or about.get("is_provisioning_key"):
        raise KeyRefused("This is a management key. It can't ask models. Make an ordinary API key.")
