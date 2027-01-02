import asyncio
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass(slots=True)
class ProviderAPIError(Exception):
    service: str
    message: str
    status_code: int | None = None
    # The provider doesn't accept the key. ``status_code`` doesn't say so: see below.
    refused: bool = False
    # The provider's own number for what is wrong, when it gives one in Cloudflare's form.
    code: int | None = None

    def __str__(self) -> str:
        return self.message

    @property
    def unsure(self) -> bool:
        """What was asked may have been done: there was no answer, or none that says no."""
        return not self.refused and (
            self.status_code is None or self.status_code < 400 or self.status_code >= 500
        )


def _reason(response: httpx.Response) -> str:
    """What the provider says is wrong, when it says so in Cloudflare's form."""
    try:
        errors = response.json()["errors"]
        return " ".join(str(error["message"]) for error in errors)[:300]
    except (ValueError, KeyError, TypeError):
        return ""


_NOT_REACHED = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


def _code(response: httpx.Response) -> int | None:
    try:
        code = response.json()["errors"][0]["code"]
    except (ValueError, KeyError, TypeError, IndexError):
        return None
    return code if isinstance(code, int) else None


async def _send_with_retries(
    client: httpx.AsyncClient,
    *,
    service: str,
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
    files: dict[str, Any] | None = None,
    content: bytes | None = None,
    max_attempts: int = 3,
    timeout: float | None = None,
    once: bool = False,
) -> httpx.Response:
    """Send a request with retry/backoff, raising ProviderAPIError on failure.

    ``once`` is for requests that make something. They are repeated only when the provider
    surely did nothing: it wasn't reached, or it said 429. A repeat after a lost answer
    would make a second one, or be refused because the first one is there.

    Shared core for ``request_json`` and ``request_text``. Supports JSON
    (``json_body``) as well as form/multipart bodies (``data``/``files``) for
    providers whose write endpoints expect uploads (e.g. Cloudflare's BIND import).
    ``timeout`` overrides the client default per call (e.g. long LLM completions).
    """
    last_error: Exception | None = None
    repeat_after = {429} if once else {429, 500, 502, 503, 504}

    for attempt in range(1, max_attempts + 1):
        try:
            response = await client.request(
                method,
                url,
                headers=headers,
                params=params,
                json=json_body,
                data=data,
                files=files,
                content=content,
                timeout=httpx.USE_CLIENT_DEFAULT if timeout is None else timeout,
            )
        except httpx.HTTPError as exc:
            # ALL transport failures (incl. ConnectTimeout/PoolTimeout/WriteTimeout/
            # ReadError) must surface as ProviderAPIError, never raw — callers'
            # best-effort paths catch ProviderAPIError only. Nothing here raises
            # HTTPStatusError (statuses are handled below).
            last_error = exc
            if attempt == max_attempts or (once and not isinstance(exc, _NOT_REACHED)):
                break
            await asyncio.sleep(0.25 * attempt)
            continue

        if response.status_code in repeat_after and attempt < max_attempts:
            retry_after = response.headers.get("retry-after")
            delay = float(retry_after) if retry_after and retry_after.isdigit() else 0.5 * attempt
            await asyncio.sleep(delay)
            continue

        if response.status_code == 401:
            # Passed on as it is, it would tell the person at the panel to sign in again.
            raise ProviderAPIError(
                service=service, message=f"{service} refused the panel's access.", status_code=502,
                refused=True,
            )
        if response.is_error:
            raise ProviderAPIError(
                service=service,
                message=_reason(response) or f"{service} request failed: {response.text[:300]}",
                status_code=response.status_code,
                code=_code(response),
            )

        return response

    raise ProviderAPIError(service=service, message=f"{service} request failed.") from last_error


async def request_json(
    client: httpx.AsyncClient,
    *,
    service: str,
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
    files: dict[str, Any] | None = None,
    content: bytes | None = None,
    max_attempts: int = 3,
    timeout: float | None = None,
    once: bool = False,
) -> Any:
    response = await _send_with_retries(
        client,
        service=service,
        method=method,
        url=url,
        headers=headers,
        params=params,
        json_body=json_body,
        data=data,
        files=files,
        content=content,
        max_attempts=max_attempts,
        timeout=timeout,
        once=once,
    )
    if not response.content:
        return {}
    try:
        return response.json()
    except ValueError as exc:
        raise ProviderAPIError(
            service=service,
            message=f"{service} returned invalid JSON.",
            status_code=response.status_code,
        ) from exc


async def request_text(
    client: httpx.AsyncClient,
    *,
    service: str,
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    content: bytes | None = None,
    max_attempts: int = 3,
) -> str:
    """Like ``request_json`` but returns the raw response body (e.g. BIND export)."""
    response = await _send_with_retries(
        client,
        service=service,
        method=method,
        url=url,
        headers=headers,
        params=params,
        content=content,
        max_attempts=max_attempts,
    )
    return response.text
