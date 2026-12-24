"""`/api/v1/apps/{project}/analytics`: an app's visitors for the classic console, `tetra` and AI apps."""


def _login_as(client, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def _seed_engine_app(project: str = "app-x") -> None:
    """Give the bootstrap admin's tenant an engine app (TenantResource docker/app)."""
    import asyncio as _asyncio

    from sqlalchemy import select

    from app.db import session_scope
    from app.models import AdminUser, TenantResource
    from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP

    async def go() -> None:
        async with session_scope() as session:
            admin = await session.scalar(select(AdminUser).where(AdminUser.email == "admin@example.com"))
            session.add(TenantResource(
                tenant_id=admin.tenant_id, provider=PROVIDER_DOCKER, resource_type=RESOURCE_TYPE_APP,
                external_id=project, display_name=project,
            ))

    _asyncio.run(go())


def test_app_analytics_requires_auth(client):
    assert client.get("/api/v1/apps/app-x/analytics").status_code == 401


def test_app_analytics_before_the_first_visitor(client):
    _seed_engine_app()
    headers = _login_as(client, "admin@example.com", "supersecurepassword")
    resp = client.get("/api/v1/apps/app-x/analytics", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["configured"], body["ready"], body["reason"]) == (True, True, "")
    assert body["summary"] == {
        "requests": 0, "robots": 0, "failed": 0, "bytes": 0, "pageviews": 0, "visitors": 0, "visits": 0, "bounce_rate": 0, "avg_seconds": 0,
    }
    assert (len(body["series"]), body["top_pages"], body["top_referrers"]) == (7, [], [])
    assert body["counted"] is False


def test_app_analytics_unknown_app_is_404(client):
    headers = _login_as(client, "admin@example.com", "supersecurepassword")
    assert client.get("/api/v1/apps/nope/analytics", headers=headers).status_code == 404
