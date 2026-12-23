import asyncio

from app.db import init_db, session_scope
from app.models import Plan, Tenant
from app.models.admin import ROLE_OWNER
from app.models.tenant import TENANT_ACTIVE, TENANT_PENDING
from app.modules.auth.service import AuthService

# ---------------------------------------------------------------------------
# Existing model tests (preserved)
# ---------------------------------------------------------------------------

def test_plan_round_trips():
    async def go():
        await init_db()
        # init_db now seeds the free plan; just read it back and verify it.
        async with session_scope() as s:
            from sqlalchemy import select
            p = (await s.scalars(select(Plan).where(Plan.key == "free"))).one()
            assert p.max_apps == 1 and p.currency == "usd" and p.is_archived is False
    asyncio.run(go())


def test_tenant_is_active_is_derived_from_status():
    t = Tenant(name="X", slug="x", status=TENANT_PENDING)
    assert t.is_active is False
    t.status = TENANT_ACTIVE
    assert t.is_active is True


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _seed_owner_for_plans() -> None:
    async with session_scope() as session:
        auth_service = AuthService(session)
        tenant = Tenant(name="Plans Owner Tenant", slug="planownertenant", status="active")
        session.add(tenant)
        await session.flush()
        from app.models import AdminUser
        session.add(
            AdminUser(
                tenant_id=tenant.id,
                email="plansowner@x.test",
                full_name="Plans Owner",
                password_hash=auth_service.hash_password("plans-pw"),
                is_active=True,
                role=ROLE_OWNER,
            )
        )


def _login_as(client, email: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, f"Login failed: {resp.text}"
    return {"Authorization": f"Bearer {resp.json()['token']}"}


# ---------------------------------------------------------------------------
# Task 1.6: Plan CRUD API tests
# ---------------------------------------------------------------------------

def test_owner_can_list_plans(client):
    """Any authenticated admin can GET /api/v1/plans (read is open to all admins)."""
    asyncio.run(_seed_owner_for_plans())
    headers = _login_as(client, "plansowner@x.test", "plans-pw")
    resp = client.get("/api/v1/plans", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    # seeded plans (free/pro/business) should be present
    assert isinstance(body, list)
    keys = [p["key"] for p in body]
    assert "free" in keys


def test_owner_cannot_create_plan(client):
    """Owner role must receive 403 on POST /api/v1/plans."""
    asyncio.run(_seed_owner_for_plans())
    headers = _login_as(client, "plansowner@x.test", "plans-pw")
    resp = client.post(
        "/api/v1/plans",
        headers=headers,
        json={
            "key": "enterprise",
            "name": "Enterprise",
            "max_apps": 200,
            "max_domains": 200,
            "cpu_millicores": 100000,
            "mem_mb": 204800,
            "disk_mb": 1048576,
        },
    )
    assert resp.status_code == 403


def test_platform_admin_can_create_plan_and_list_it(client):
    """Platform admin can POST /api/v1/plans and the new plan appears in GET."""
    headers = _login_as(client, "admin@example.com", "supersecurepassword")

    payload = {
        "key": "enterprise",
        "name": "Enterprise",
        "max_apps": 200,
        "max_domains": 200,
        "cpu_millicores": 200000,
        "mem_mb": 204800,
        "disk_mb": 1048576,
        "sort_order": 99,
    }
    create_resp = client.post("/api/v1/plans", headers=headers, json=payload)
    assert create_resp.status_code == 200, create_resp.text

    body = create_resp.json()
    assert body["key"] == "enterprise"
    assert body["name"] == "Enterprise"
    assert body["max_apps"] == 200

    # Now list and confirm it appears
    list_resp = client.get("/api/v1/plans", headers=headers)
    assert list_resp.status_code == 200
    keys = [p["key"] for p in list_resp.json()]
    assert "enterprise" in keys


def test_create_plan_validation_422(client):
    """POST with incoherent max_apps × cpu_millicores must return 422."""
    headers = _login_as(client, "admin@example.com", "supersecurepassword")
    # max_apps=100, cpu_millicores=500 → 100*500=50000 > 500 → invalid
    resp = client.post(
        "/api/v1/plans",
        headers=headers,
        json={
            "key": "bad-plan",
            "name": "Bad Plan",
            "max_apps": 100,
            "max_domains": 10,
            "cpu_millicores": 500,
            "mem_mb": 204800,
            "disk_mb": 1048576,
        },
    )
    assert resp.status_code == 422


def _plan(**changes: object) -> dict[str, object]:
    return {
        "key": "studio", "name": "Studio", "max_apps": 4, "max_domains": 5,
        "cpu_millicores": 2000, "mem_mb": 2048, "disk_mb": 10240, **changes,
    }


def test_a_taken_key_is_refused_in_words(client):
    headers = _login_as(client, "admin@example.com", "supersecurepassword")
    assert client.post("/api/v1/plans", headers=headers, json=_plan()).status_code == 200
    again = client.post("/api/v1/plans", headers=headers, json=_plan(key=" Studio "))
    assert again.status_code == 422
    assert again.json()["detail"] == "There is already a plan with the key studio."


def test_a_plan_too_small_for_its_apps_says_what_they_need(client):
    headers = _login_as(client, "admin@example.com", "supersecurepassword")
    for changes, sentence in (
        ({"cpu_millicores": 1500}, "4 apps need 2 vCPU, and this plan has 1.5."),
        ({"mem_mb": 1024}, "4 apps need 2048 MB of memory, and this plan has 1024 MB."),
        ({"max_apps": 1, "cpu_millicores": 100}, "1 app needs 0.5 vCPU, and this plan has 0.1."),
    ):
        answer = client.post("/api/v1/plans", headers=headers, json=_plan(**changes))
        assert (answer.status_code, answer.json()["detail"]) == (422, sentence)


def test_platform_admin_can_update_plan(client):
    """PATCH /api/v1/plans/{plan_id} updates a plan field."""
    headers = _login_as(client, "admin@example.com", "supersecurepassword")

    # Read the free plan
    list_resp = client.get("/api/v1/plans", headers=headers)
    free = next(p for p in list_resp.json() if p["key"] == "free")
    plan_id = free["id"]

    patch_resp = client.patch(
        f"/api/v1/plans/{plan_id}",
        headers=headers,
        json={"name": "Free Updated"},
    )
    assert patch_resp.status_code == 200, patch_resp.text
    assert patch_resp.json()["name"] == "Free Updated"


def test_owner_cannot_update_plan(client):
    """Owner must receive 403 on PATCH /api/v1/plans/{plan_id}."""
    asyncio.run(_seed_owner_for_plans())
    headers_admin = _login_as(client, "admin@example.com", "supersecurepassword")
    list_resp = client.get("/api/v1/plans", headers=headers_admin)
    free = next(p for p in list_resp.json() if p["key"] == "free")
    plan_id = free["id"]

    headers_owner = _login_as(client, "plansowner@x.test", "plans-pw")
    resp = client.patch(
        f"/api/v1/plans/{plan_id}",
        headers=headers_owner,
        json={"name": "Hacked"},
    )
    assert resp.status_code == 403


def test_platform_admin_can_archive_plan(client):
    """POST /api/v1/plans/{plan_id}/archive marks plan as archived."""
    headers = _login_as(client, "admin@example.com", "supersecurepassword")

    # Create a plan to archive
    create_resp = client.post(
        "/api/v1/plans",
        headers=headers,
        json={
            "key": "to-archive",
            "name": "Archive Me",
            "max_apps": 1,
            "max_domains": 1,
            "cpu_millicores": 500,
            "mem_mb": 512,
            "disk_mb": 2048,
        },
    )
    assert create_resp.status_code == 200
    plan_id = create_resp.json()["id"]

    archive_resp = client.post(f"/api/v1/plans/{plan_id}/archive", headers=headers)
    assert archive_resp.status_code == 200, archive_resp.text
    assert archive_resp.json()["is_archived"] is True

    # Default list (include_archived=false) should not include it
    list_resp = client.get("/api/v1/plans", headers=headers)
    ids = [p["id"] for p in list_resp.json()]
    assert plan_id not in ids

    # With include_archived=true it should appear
    list_all_resp = client.get("/api/v1/plans?include_archived=true", headers=headers)
    ids_all = [p["id"] for p in list_all_resp.json()]
    assert plan_id in ids_all


def test_plan_has_mail_limits(client):
    """A plan says how many mailboxes a team may have and how much mail storage in all."""
    headers = _login_as(client, "admin@example.com", "supersecurepassword")
    plans = {p["key"]: p for p in client.get("/api/v1/plans", headers=headers).json()}
    assert [(plans[k]["max_mailboxes"], plans[k]["mail_storage_mb"]) for k in ("free", "pro", "business")] == [
        (1, 1024), (25, 25600), (200, 204800),
    ]
    made = client.post(
        "/api/v1/plans", headers=headers,
        json={"key": "mailer", "name": "Mailer", "max_apps": 1, "max_domains": 1, "cpu_millicores": 500,
              "mem_mb": 512, "disk_mb": 1024, "max_mailboxes": 5, "mail_storage_mb": 5120},
    )
    assert made.status_code in (200, 201), made.text
    assert (made.json()["max_mailboxes"], made.json()["mail_storage_mb"]) == (5, 5120)
    changed = client.patch(f"/api/v1/plans/{made.json()['id']}", headers=headers, json={"max_mailboxes": 7})
    assert (changed.json()["max_mailboxes"], changed.json()["mail_storage_mb"]) == (7, 5120)


def _latest(client, headers) -> dict[str, str]:
    return client.get("/api/v1/audit", headers=headers).json()["events"][0]


def test_plan_changes_are_in_the_audit_log(client):
    headers = _login_as(client, "admin@example.com", "supersecurepassword")
    plan = client.post("/api/v1/plans", headers=headers, json=_plan()).json()
    created = _latest(client, headers)
    assert (created["action"], created["target"]) == ("plan.create", "studio")
    assert created["actor_email"] == "admin@example.com"

    path = f"/api/v1/plans/{plan['id']}"
    # Only what is different counts, and a description is named, not quoted.
    changed = {"name": "Studio", "price_cents": 1900, "max_apps": 3, "description": "For small studios"}
    assert client.patch(path, headers=headers, json=changed).status_code == 200
    event = _latest(client, headers)
    assert (event["action"], event["target"]) == ("plan.update", "studio")
    assert event["details"] == "description, price_cents 0 to 1900, max_apps 4 to 3"

    assert client.post(f"{path}/archive", headers=headers).status_code == 200
    assert _latest(client, headers)["action"] == "plan.archive"


def test_a_plan_change_that_is_refused_or_changes_nothing_is_not_recorded(client):
    headers = _login_as(client, "admin@example.com", "supersecurepassword")
    plan = client.post("/api/v1/plans", headers=headers, json=_plan()).json()
    path = f"/api/v1/plans/{plan['id']}"
    assert client.patch(path, headers=headers, json={"max_apps": 99}).status_code == 422
    assert client.patch(path, headers=headers, json={"name": "Studio"}).status_code == 200
    assert _latest(client, headers)["action"] == "plan.create"


def test_the_plan_new_teams_start_on_cannot_be_archived(client):
    headers = _login_as(client, "admin@example.com", "supersecurepassword")
    plans = client.get("/api/v1/plans", headers=headers).json()
    assert [p["key"] for p in plans if p["is_default"]] == ["free"]
    free = next(p for p in plans if p["is_default"])
    answer = client.post(f"/api/v1/plans/{free['id']}/archive", headers=headers)
    assert answer.status_code == 409
    assert answer.json()["detail"] == "New teams start on this plan, so it can't be archived."
    assert "free" in [p["key"] for p in client.get("/api/v1/plans", headers=headers).json()]
