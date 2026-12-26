"""/api/v1/account/notifications — outbound webhook channel CRUD + test send."""

import asyncio
import os
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.db import session_scope
from app.models import AdminUser, NotificationChannel, TenantInvite

ADMIN_EMAIL = os.environ.get("ADMIN_BOOTSTRAP_EMAIL", "admin@example.com")
ADMIN_PASS = os.environ.get("ADMIN_BOOTSTRAP_PASSWORD", "supersecurepassword")


def _headers(client) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASS})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_requires_auth(client):
    assert client.get("/api/v1/account/notifications").status_code == 401


def test_create_list_delete_flow(client):
    headers = _headers(client)

    # Create — secret returned once, event normalized.
    created = client.post(
        "/api/v1/account/notifications",
        headers=headers,
        json={"name": "Slack", "url": "https://hooks.example.com/abc", "events": "*"},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["secret"].startswith("whsec_")
    assert body["name"] == "Slack"
    channel_id = body["id"]

    # List — no secret field leaks.
    listed = client.get("/api/v1/account/notifications", headers=headers).json()
    assert len(listed) == 1
    assert "secret" not in listed[0]
    assert listed[0]["id"] == channel_id

    # Delete.
    assert client.delete(f"/api/v1/account/notifications/{channel_id}", headers=headers).status_code == 200
    assert client.get("/api/v1/account/notifications", headers=headers).json() == []
    # Deleting again -> 404.
    assert client.delete(f"/api/v1/account/notifications/{channel_id}", headers=headers).status_code == 404


def test_rejects_non_http_url(client):
    headers = _headers(client)
    bad = client.post(
        "/api/v1/account/notifications",
        headers=headers,
        json={"name": "x", "url": "ftp://nope"},
    )
    assert bad.status_code == 400


def test_test_endpoint_reports_delivery_result(client):
    headers = _headers(client)
    # An unroutable target so delivery deterministically fails (no external network).
    created = client.post(
        "/api/v1/account/notifications",
        headers=headers,
        json={"name": "dead", "url": "http://127.0.0.1:9/hook"},
    ).json()
    result = client.post(
        f"/api/v1/account/notifications/{created['id']}/test", headers=headers
    )
    assert result.status_code == 200
    payload = result.json()
    assert payload["ok"] is False
    assert payload["status"]  # a human-readable label ("unreachable" / "http …")

    # 404 for an unknown channel.
    assert client.post("/api/v1/account/notifications/nope/test", headers=headers).status_code == 404


def test_times_say_that_they_are_utc(client):
    """SQLite gives them back without a zone, and a browser takes that for its own."""
    headers = _headers(client)
    assert client.post(
        "/api/v1/account/notifications", headers=headers,
        json={"name": "Slack", "url": "https://hooks.example.com/abc", "events": "*"},
    ).status_code == 201
    assert client.post(
        "/api/v1/account/tokens", headers=headers, json={"name": "laptop", "expires_in_days": 30}
    ).status_code == 201

    async def use() -> None:
        async with session_scope() as session:
            await session.execute(
                update(NotificationChannel).values(last_delivered_at=datetime(2026, 12, 26, 0, 30, tzinfo=UTC))
            )
            admin = await session.scalar(select(AdminUser).where(AdminUser.email == ADMIN_EMAIL))
            session.add(
                TenantInvite(
                    tenant_id=admin.tenant_id, email="new@example.com", role="member", token_hash="x",
                    expires_at=datetime.now(UTC) + timedelta(days=7),
                )
            )

    asyncio.run(use())
    (channel,) = client.get("/api/v1/account/notifications", headers=headers).json()
    assert channel["last_delivered_at"] == "2026-12-26T00:30:00+00:00"
    (key,) = client.get("/api/v1/account/tokens", headers=headers).json()
    team = client.get("/api/v1/team", headers=headers).json()
    (invite,) = team["invites"]
    for when in (
        channel["created_at"], key["created_at"], key["expires_at"], team["members"][0]["last_login_at"],
        team["members"][0]["created_at"], invite["created_at"], invite["expires_at"],
    ):
        assert datetime.fromisoformat(when).utcoffset() == timedelta(0), when
