"""What GitHub tells about a repository, and what the panel does then."""

import json

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DeployHook, Tenant
from app.modules.deploys.service import DeploysService
from app.services.code_hosts import host_of
from app.services.github_webhook import branch_from_ref, push_ref
from app.services.refusals import Refused

_IGNORED = {"ok": True, "ignored": True}


async def heard(
    service: DeploysService, session: AsyncSession, hook: DeployHook, event: str, body: bytes
) -> tuple[int, dict]:
    """The status and the answer for GitHub. The signature has been checked."""
    if event == "ping":
        return 200, {"ok": True, "pong": True}
    if event not in {"push", "delete"}:
        return 200, {**_IGNORED, "event": event}
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise Refused("Invalid JSON.") from exc

    if await host_of(session, hook.tenant_id, hook.project):
        return 200, {**_IGNORED, "reason": "The app is deployed in another way."}

    # A deleted branch comes twice, as a `delete` and as a push with deleted=true. Removing its
    # preview again does nothing.
    if event == "delete":
        if payload.get("ref_type") != "branch" or not hook.previews:
            return 200, _IGNORED
        return await _branch_gone(service, hook, str(payload.get("ref") or ""))

    branch = branch_from_ref(push_ref(payload))
    if not branch:  # tag pushes and malformed refs
        return 200, _IGNORED
    # Only an active team can put something on the server. What it takes off is handled as before.
    team = await session.get(Tenant, hook.tenant_id) if hook.tenant_id else None
    if hook.tenant_id and not payload.get("deleted") and not (team and team.is_active):
        return 200, {**_IGNORED, "reason": "The team isn't active."}

    if branch == hook.ref:
        if payload.get("deleted"):
            return 200, _IGNORED
        deployment_id = await service.redeploy_for_tenant(
            hook.tenant_id, git_url=hook.git_url, ref=hook.ref, project=hook.project, port=hook.port,
        )
        return 202, {"ok": True, "deployment_id": deployment_id}

    if not hook.previews:
        return 200, {**_IGNORED, "reason": f"branch '{branch}' != '{hook.ref}'"}
    if payload.get("deleted"):
        return await _branch_gone(service, hook, branch)
    deployment_id, domain = await service.deploy_preview_for_tenant(
        hook.tenant_id, git_url=hook.git_url, branch=branch, project=hook.project, port=hook.port,
    )
    return 202, {"ok": True, "preview": True, "deployment_id": deployment_id, "domain": domain}


async def _branch_gone(service: DeploysService, hook: DeployHook, branch: str) -> tuple[int, dict]:
    removed = await service.teardown_preview_for_branch(hook.tenant_id, hook.project, branch)
    return 200, {"ok": True, "preview_removed": removed}
