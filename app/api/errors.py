"""How a refusal or a failure becomes an answer. Endpoints only catch what they answer differently."""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.services.builder import BuildError
from app.services.docker_engine import DockerEngineError
from app.services.http import ProviderAPIError
from app.services.plugin_state import PluginDisabled
from app.services.quota import QuotaExceeded
from app.services.refusals import Refused

logger = logging.getLogger("app.errors")


def _with_code(request: Request, status_code: int, detail: str, code: str, **more: object) -> JSONResponse:
    request_id = getattr(request.state, "request_id", "")
    return JSONResponse(
        status_code=status_code, content={"code": code, "detail": detail, "request_id": request_id, **more}
    )


async def _refused(request: Request, exc: Refused) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


async def _engine_failed(request: Request, exc: DockerEngineError | BuildError) -> JSONResponse:
    if exc.code is None:
        logger.warning("%s %s: %s", request.method, request.url.path, exc.message)
    return JSONResponse(status_code=exc.code or 502, content={"detail": exc.message})


async def _provider_failed(request: Request, exc: ProviderAPIError) -> JSONResponse:
    # Its status is passed on only when it says no. An answer that can't be read comes with a 200.
    says_no = exc.status_code is not None and exc.status_code >= 400
    if not says_no or exc.status_code >= 500:
        logger.warning("%s %s: %s: %s", request.method, request.url.path, exc.service, exc.message)
    return _with_code(
        request, exc.status_code if says_no else 502, exc.message, code="provider_error", provider=exc.service
    )


async def _over_quota(request: Request, exc: QuotaExceeded) -> JSONResponse:
    return _with_code(
        request, 402, exc.reason, code="quota_exceeded",
        # From before `code`, and still read.
        error=exc.error, reason=exc.reason, limit=exc.limit, used=exc.used,
    )


async def _plugin_off(request: Request, exc: PluginDisabled) -> JSONResponse:
    return _with_code(request, 404, exc.message, code="plugin_disabled", plugin=exc.key)


def add_error_answers(app: FastAPI) -> None:
    app.add_exception_handler(Refused, _refused)
    app.add_exception_handler(DockerEngineError, _engine_failed)
    app.add_exception_handler(BuildError, _engine_failed)
    app.add_exception_handler(ProviderAPIError, _provider_failed)
    app.add_exception_handler(QuotaExceeded, _over_quota)
    app.add_exception_handler(PluginDisabled, _plugin_off)
