"""Task 3.2: QuotaService — usage + atomic check_and_reserve + release.

RED → GREEN sequence (run with pytest -q tests/test_quota.py).
"""

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.db.session import init_db
from app.models import AdminUser, Deployment, Plan, Tenant, TenantResource
from app.models.deployment import STATUS_BUILDING, STATUS_QUEUED
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.modules.auth.service import AuthService
from app.modules.deploys.service import DeploysService
from app.services import placement
from app.services.docker_engine import DockerEngineError
from app.services.quota import Allocation, QuotaExceeded, QuotaService

# ---------------------------------------------------------------------------
# Seed helpers
# ---------------------------------------------------------------------------

TENANT_ID: str = ""
PLAN_ID: str = ""


async def _seed() -> tuple[str, str]:
    """Seed a plan with max_apps=1 and a tenant assigned to it."""
    await init_db()
    async with session_scope() as session:
        plan = Plan(
            key="quota_test_plan",
            name="Quota Test",
            max_apps=1,
            max_domains=0,
            cpu_millicores=500,
            mem_mb=512,
            disk_mb=2048,
        )
        session.add(plan)
        await session.flush()

        tenant = Tenant(name="Quota Tenant", slug="quota-tenant", status="active", plan_id=plan.id)
        session.add(tenant)
        await session.flush()

        return tenant.id, plan.id


async def _seed_deployment(tenant_id: str, project: str, status: str) -> None:
    """Seed a Deployment row with the given status."""
    async with session_scope() as session:
        dep = Deployment(
            tenant_id=tenant_id,
            project=project,
            status=status,
        )
        session.add(dep)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestQuotaReserveAndRelease:
    """check_and_reserve / release lifecycle."""

    def setup_method(self):
        self.tenant_id, self.plan_id = asyncio.run(_seed())

    def test_first_reserve_succeeds(self):
        """Reserving app#1 under a max_apps=1 plan must succeed and insert a TenantResource."""

        async def run():
            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                alloc = Allocation(cpu_millicores=500, mem_mb=512, disk_mb=1024)
                await svc.check_and_reserve("app1", alloc, "App One")
            # Verify the row was committed.
            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                u = await svc.usage()
                assert u["apps"] == 1

        asyncio.run(run())

    def test_second_reserve_raises_quota_exceeded(self):
        """Reserving a second app when max_apps=1 must raise QuotaExceeded."""

        async def run():
            # Reserve first app.
            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                alloc = Allocation(cpu_millicores=500, mem_mb=512, disk_mb=1024)
                await svc.check_and_reserve("app1", alloc, "App One")

            # Second reserve must raise.
            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                alloc = Allocation(cpu_millicores=500, mem_mb=512, disk_mb=1024)
                with pytest.raises(QuotaExceeded) as exc_info:
                    await svc.check_and_reserve("app2", alloc, "App Two")

            exc = exc_info.value
            assert exc.reason == "apps"
            assert exc.limit == 1
            assert exc.used == 1
            assert exc.error == "quota_exceeded"

        asyncio.run(run())

    def test_platform_scope_tenant_bypasses_app_quota(self):
        """The platform-scope operator tenant is exempt from the app-count cap:
        a second app under a max_apps=1 plan must still succeed."""

        async def run():
            async with session_scope() as session:
                tenant = await session.get(Tenant, self.tenant_id)
                tenant.is_platform_scope = True

            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                alloc = Allocation(cpu_millicores=500, mem_mb=512, disk_mb=1024)
                await svc.check_and_reserve("app1", alloc, "App One")
                await svc.check_and_reserve("app2", alloc, "App Two")

            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                u = await svc.usage()
                assert u["apps"] == 2  # both reserved despite max_apps=1

        asyncio.run(run())

    def test_release_removes_row_and_allows_new_reserve(self):
        """release() removes the reservation so a subsequent reserve succeeds."""

        async def run():
            # Reserve.
            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                alloc = Allocation(cpu_millicores=500, mem_mb=512, disk_mb=1024)
                await svc.check_and_reserve("app1", alloc, "App One")

            # Release.
            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                await svc.release("app1")

            # Now a new reserve for "app2" should succeed.
            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                alloc = Allocation(cpu_millicores=500, mem_mb=512, disk_mb=1024)
                await svc.check_and_reserve("app2", alloc, "App Two")

            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                u = await svc.usage()
                assert u["apps"] == 1  # app2 now exists, app1 was released

        asyncio.run(run())


class TestQuotaUsage:
    """usage() accurately reflects TenantResource rows + in-flight Deployment rows."""

    def setup_method(self):
        self.tenant_id, self.plan_id = asyncio.run(_seed())

    def test_usage_empty(self):
        async def run():
            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                u = await svc.usage()
                assert u == {"apps": 0, "cpu_millicores": 0, "mem_mb": 0, "disk_mb": 0}

        asyncio.run(run())

    def test_usage_counts_reserved_app_resources(self):
        """usage() sums cpu/mem/disk from reservation rows."""

        async def run():
            async with session_scope() as session:
                session.add(
                    TenantResource(
                        tenant_id=self.tenant_id,
                        provider=PROVIDER_DOCKER,
                        resource_type=RESOURCE_TYPE_APP,
                        external_id="app-x",
                        display_name="App X",
                        cpu_millicores=250,
                        mem_mb=256,
                        disk_mb=512,
                    )
                )

            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                u = await svc.usage()
                assert u["apps"] == 1
                assert u["cpu_millicores"] == 250
                assert u["mem_mb"] == 256
                assert u["disk_mb"] == 512

        asyncio.run(run())

    def test_usage_counts_inflight_deployment_queued(self):
        """In-flight Deployments with status 'queued' count toward apps."""

        async def run():
            await _seed_deployment(self.tenant_id, "dep-q", STATUS_QUEUED)
            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                u = await svc.usage()
                assert u["apps"] == 1

        asyncio.run(run())

    def test_usage_counts_inflight_deployment_building(self):
        """In-flight Deployments with status 'building' count toward apps."""

        async def run():
            await _seed_deployment(self.tenant_id, "dep-b", STATUS_BUILDING)
            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                u = await svc.usage()
                assert u["apps"] == 1

        asyncio.run(run())

    def test_usage_coalesces_null_columns_to_config_defaults(self):
        """NULL cpu/mem/disk in TenantResource rows fall back to config defaults."""
        from app.config import get_settings

        cfg = get_settings()

        async def run():
            async with session_scope() as session:
                session.add(
                    TenantResource(
                        tenant_id=self.tenant_id,
                        provider=PROVIDER_DOCKER,
                        resource_type=RESOURCE_TYPE_APP,
                        external_id="app-null",
                        display_name="Null App",
                        cpu_millicores=None,
                        mem_mb=None,
                        disk_mb=None,
                    )
                )

            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                u = await svc.usage()
                assert u["cpu_millicores"] == cfg.default_app_cpu_millicores
                assert u["mem_mb"] == cfg.default_app_mem_mb
                assert u["disk_mb"] == cfg.default_app_disk_mb

        asyncio.run(run())

    def test_usage_combined_resources_and_inflight(self):
        """usage() adds TenantResource app count + in-flight Deployment count (distinct projects)."""

        async def run():
            # Seed 1 TenantResource app and 1 in-flight deployment for a DIFFERENT project.
            async with session_scope() as session:
                session.add(
                    TenantResource(
                        tenant_id=self.tenant_id,
                        provider=PROVIDER_DOCKER,
                        resource_type=RESOURCE_TYPE_APP,
                        external_id="app-combined",
                        display_name="Combined",
                        cpu_millicores=500,
                        mem_mb=512,
                        disk_mb=1024,
                    )
                )

            await _seed_deployment(self.tenant_id, "dep-combined", STATUS_BUILDING)

            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                u = await svc.usage()
                assert u["apps"] == 2

        asyncio.run(run())


async def _seed_max2() -> tuple[str, str]:
    """Seed a plan with max_apps=2 and a tenant assigned to it."""
    await init_db()
    async with session_scope() as session:
        plan = Plan(
            key="quota_test_plan_2",
            name="Quota Test 2",
            max_apps=2,
            max_domains=0,
            cpu_millicores=500,
            mem_mb=512,
            disk_mb=2048,
        )
        session.add(plan)
        await session.flush()

        tenant = Tenant(name="Quota Tenant 2", slug="quota-tenant-2", status="active", plan_id=plan.id)
        session.add(tenant)
        await session.flush()

        return tenant.id, plan.id


class TestQuotaDedup:
    """De-duplication: a project with both a TenantResource reservation AND an in-flight
    Deployment must be counted ONCE, not twice."""

    def setup_method(self):
        self.tenant_id, self.plan_id = asyncio.run(_seed_max2())

    def test_reserved_app_with_inflight_deploy_counts_once(self):
        """An app that has a TenantResource reservation AND an in-flight Deployment
        for the same project must not be double-counted in usage()."""

        async def run():
            # Reserve "app1" (creates TenantResource with external_id="app1").
            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                alloc = Allocation(cpu_millicores=500, mem_mb=512, disk_mb=1024)
                await svc.check_and_reserve("app1", alloc, "App One")

            # Seed an in-flight Deployment for the SAME project "app1".
            await _seed_deployment(self.tenant_id, "app1", STATUS_BUILDING)

            # Must count as 1 (not 2) — reservation is authoritative.
            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                u = await svc.usage()
                assert u["apps"] == 1, f"Expected 1 (de-duped), got {u['apps']}"

        asyncio.run(run())

    def test_reserved_app_with_inflight_does_not_block_second_reserve(self):
        """With max_apps=2: reserving app1 + an in-flight deploy for app1 must NOT
        prevent reserving a distinct app2 (the first slot must not be double-counted)."""

        async def run():
            # Reserve "app1".
            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                alloc = Allocation(cpu_millicores=500, mem_mb=512, disk_mb=1024)
                await svc.check_and_reserve("app1", alloc, "App One")

            # Seed an in-flight Deployment for the SAME project "app1".
            await _seed_deployment(self.tenant_id, "app1", STATUS_BUILDING)

            # Reserving "app2" must succeed — only 1 slot used (not 2).
            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                alloc = Allocation(cpu_millicores=500, mem_mb=512, disk_mb=1024)
                await svc.check_and_reserve("app2", alloc, "App Two")

        asyncio.run(run())

    def test_inflight_deploy_without_reservation_still_counts(self):
        """An in-flight Deployment for a project with NO TenantResource reservation
        must still be counted (safety-net path preserved)."""

        async def run():
            # Only a Deployment, no TenantResource.
            await _seed_deployment(self.tenant_id, "new-app", STATUS_QUEUED)

            async with session_scope() as session:
                svc = QuotaService(session, self.tenant_id)
                u = await svc.usage()
                assert u["apps"] == 1, f"Expected 1 (unresered in-flight), got {u['apps']}"

        asyncio.run(run())


# ---------------------------------------------------------------------------
# Task 3.5a: GET /api/v1/usage endpoint
# ---------------------------------------------------------------------------


async def _seed_usage_tenant(max_apps: int = 3) -> None:
    """Seed a plan + tenant + admin for usage endpoint tests."""
    await init_db()
    async with session_scope() as session:
        auth_service = AuthService(session)
        plan = Plan(
            key=f"usage_test_plan_{max_apps}",
            name=f"Usage Test Plan (max={max_apps})",
            max_apps=max_apps,
            max_domains=5,
            cpu_millicores=8000,
            mem_mb=4096,
            disk_mb=20480,
        )
        session.add(plan)
        await session.flush()

        tenant = Tenant(name="Usage Tenant", slug="usage-t", status="active", plan_id=plan.id)
        session.add(tenant)
        await session.flush()

        session.add(
            AdminUser(
                tenant_id=tenant.id,
                email="owner@usage.test",
                full_name="Usage Owner",
                password_hash=auth_service.hash_password("usage-pass"),
                is_active=True,
            )
        )
        # Seed 1 reserved app.
        session.add(
            TenantResource(
                tenant_id=tenant.id,
                provider=PROVIDER_DOCKER,
                resource_type=RESOURCE_TYPE_APP,
                external_id="usage-app-1",
                display_name="Usage App 1",
                cpu_millicores=500,
                mem_mb=512,
                disk_mb=1024,
            )
        )


def _login_usage(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login", json={"email": "owner@usage.test", "password": "usage-pass"}
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['token']}"}


class TestUsageEndpoint:
    """GET /api/v1/usage — per-tenant quota endpoint (Task 3.5a)."""

    def test_usage_returns_200_with_correct_body(self, client: TestClient):
        """Seed 1 app on a max_apps=3 plan; expect apps_used=1, apps_limit=3, enforced=[apps]."""
        asyncio.run(_seed_usage_tenant(max_apps=3))
        headers = _login_usage(client)

        response = client.get("/api/v1/usage", headers=headers)
        assert response.status_code == 200, response.text

        body = response.json()
        assert body["apps_used"] == 1
        assert body["apps_limit"] == 3
        assert body["enforced"] == ["apps"]
        assert body["plan_key"] == "usage_test_plan_3"
        assert body["plan_name"] == "Usage Test Plan (max=3)"
        # Advisory dims are present.
        assert "cpu_millicores_used" in body
        assert "mem_mb_used" in body
        assert "disk_mb_used" in body
        assert "domains_used" in body
        assert "domains_limit" in body

    def test_usage_requires_auth(self, client: TestClient):
        """GET /api/v1/usage without a token must return 401."""
        asyncio.run(_seed_usage_tenant(max_apps=3))
        response = client.get("/api/v1/usage")
        assert response.status_code == 401


# ---------------------------------------------------------------------------
# D1: git-deploy over-quota → 402
# ---------------------------------------------------------------------------


async def _seed_git_deploy_quota_tenant() -> None:
    """Seed a plan with max_apps=1, a tenant, admin, and one already-reserved app."""
    from app.db.session import init_db

    await init_db()
    async with session_scope() as session:
        auth_service = AuthService(session)
        plan = Plan(
            key="git_deploy_quota_plan",
            name="Git Deploy Quota Plan",
            max_apps=1,
            max_domains=0,
            cpu_millicores=500,
            mem_mb=512,
            disk_mb=2048,
        )
        session.add(plan)
        await session.flush()

        tenant = Tenant(name="Git Deploy Tenant", slug="git-deploy-t", status="active", plan_id=plan.id)
        session.add(tenant)
        await session.flush()

        session.add(
            AdminUser(
                tenant_id=tenant.id,
                email="owner@gitdeploy.test",
                full_name="Git Deploy Owner",
                password_hash=auth_service.hash_password("gitdeploy-pass"),
                is_active=True,
            )
        )
        # Already occupies the single slot.
        session.add(
            TenantResource(
                tenant_id=tenant.id,
                provider=PROVIDER_DOCKER,
                resource_type=RESOURCE_TYPE_APP,
                external_id="existing-app",
                display_name="Existing App",
            )
        )


def _login_git_deploy(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login", json={"email": "owner@gitdeploy.test", "password": "gitdeploy-pass"}
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['token']}"}


def test_git_deploy_over_quota_returns_402(client: TestClient, monkeypatch):
    """POST /api/v1/deploys/git with max_apps=1 already occupied → 402 quota_exceeded.

    The builder and engine are mocked so no real build runs; quota enforcement
    happens synchronously before the build task is created.
    """
    asyncio.run(_seed_git_deploy_quota_tenant())
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)

    # Mock the builder and engine so they never run — quota check happens before them.
    async def fake_build(self, git_url, ref, *, project, on_line=None, **_):
        raise AssertionError("build should not be reached when quota is exceeded")

    async def fake_deploy(self, project, compose_yaml, env=None, **_):
        raise AssertionError("deploy should not be reached when quota is exceeded")

    monkeypatch.setattr("app.services.builder.Builder.build_from_git", fake_build)
    monkeypatch.setattr("app.services.docker_engine.DockerEngine.deploy_stack", fake_deploy)

    headers = _login_git_deploy(client)
    response = client.post(
        "/api/v1/deploys/git",
        headers=headers,
        json={"git_url": "https://github.com/example/repo.git", "ref": "main", "name": "new-app", "port": 3000},
    )
    assert response.status_code == 402, response.text
    body = response.json()
    assert body["error"] == "quota_exceeded"
    assert body["reason"] == "apps"
    assert body["limit"] == 1
    assert body["used"] == 1


# ---------------------------------------------------------------------------
# plan_allocation — per-app resource sizing derived from the tenant's plan
# ---------------------------------------------------------------------------


async def _seed_tenant_with_plan(
    *, max_apps: int, cpu: int, mem: int, disk: int, key: str
) -> str:
    """Seed a tenant on a plan with the given totals; return the tenant id."""
    await init_db()
    async with session_scope() as session:
        plan = Plan(
            key=key,
            name=key,
            max_apps=max_apps,
            max_domains=0,
            cpu_millicores=cpu,
            mem_mb=mem,
            disk_mb=disk,
        )
        session.add(plan)
        await session.flush()
        tenant = Tenant(name=key, slug=key, status="active", plan_id=plan.id)
        session.add(tenant)
        await session.flush()
        return tenant.id


class TestPlanAllocation:
    """plan_allocation slices the plan's total budget per app, floored at defaults."""

    def test_free_equivalent_plan_matches_defaults(self):
        cfg = get_settings()
        tenant_id = asyncio.run(
            _seed_tenant_with_plan(max_apps=1, cpu=500, mem=512, disk=2048, key="alloc-free")
        )

        async def _run():
            async with session_scope() as session:
                return await QuotaService(session, tenant_id).plan_allocation()

        alloc = asyncio.run(_run())
        assert alloc.cpu_millicores == cfg.default_app_cpu_millicores
        assert alloc.mem_mb == cfg.default_app_mem_mb
        assert alloc.disk_mb == cfg.default_app_disk_mb

    def test_large_plan_grants_bigger_per_app_share(self):
        # 8000/8192/40960 over 10 apps → 800/819/4096 per app (all above defaults).
        tenant_id = asyncio.run(
            _seed_tenant_with_plan(max_apps=10, cpu=8000, mem=8192, disk=40960, key="alloc-pro")
        )

        async def _run():
            async with session_scope() as session:
                return await QuotaService(session, tenant_id).plan_allocation()

        alloc = asyncio.run(_run())
        assert alloc.cpu_millicores == 800
        assert alloc.mem_mb == 819
        assert alloc.disk_mb == 4096

    def test_never_below_defaults_when_share_is_tiny(self):
        # A plan whose per-app slice would be tiny is floored at the global defaults.
        cfg = get_settings()
        tenant_id = asyncio.run(
            _seed_tenant_with_plan(max_apps=100, cpu=1000, mem=1024, disk=4096, key="alloc-floor")
        )

        async def _run():
            async with session_scope() as session:
                return await QuotaService(session, tenant_id).plan_allocation()

        alloc = asyncio.run(_run())
        assert alloc.cpu_millicores == cfg.default_app_cpu_millicores
        assert alloc.mem_mb == cfg.default_app_mem_mb
        assert alloc.disk_mb == cfg.default_app_disk_mb


def _slowly(monkeypatch, name: str) -> None:
    """Whoever asked ``name`` waits a moment before going on, so that two at once both have asked."""
    ask = getattr(QuotaService, name)

    async def asked(self, *args):
        answer = await ask(self, *args)
        await asyncio.sleep(0.05)
        return answer

    monkeypatch.setattr(QuotaService, name, asked)


async def _reserve(tenant_id: str, project: str) -> None:
    async with session_scope() as session:
        allocation = Allocation(cpu_millicores=500, mem_mb=512, disk_mb=1024)
        await QuotaService(session, tenant_id).check_and_reserve(project, allocation, project)


async def _reserved() -> list[str]:
    async with session_scope() as session:
        return list(await session.scalars(select(TenantResource.external_id)))


def test_apps_added_at_the_same_moment_count_each_other(monkeypatch):
    tenant_id, _ = asyncio.run(_seed())
    _slowly(monkeypatch, "_count_apps")

    async def go():
        return await asyncio.gather(
            *(_reserve(tenant_id, name) for name in ("one", "two", "three")), return_exceptions=True
        )

    assert sorted(type(answer).__name__ for answer in asyncio.run(go())) == [
        "NoneType", "QuotaExceeded", "QuotaExceeded",
    ]
    assert len(asyncio.run(_reserved())) == 1


def test_two_teams_asking_for_one_name_at_the_same_moment_dont_both_get_it(monkeypatch):
    acme, _ = asyncio.run(_seed())
    other = asyncio.run(_seed_tenant_with_plan(max_apps=5, cpu=500, mem=512, disk=2048, key="other"))

    async def go():
        async def deploy(tenant_id):
            return await DeploysService(None).start_deploy_for_tenant(
                tenant_id, git_url="https://github.com/x/y", ref="main", name="same", port=3000
            )

        return await asyncio.gather(deploy(acme), deploy(other), return_exceptions=True)

    async def no_build(self, *args, **more):
        return None

    async def both_look(*args, **more):
        await look(*args, **more)
        await asyncio.sleep(0.05)

    look = placement.ensure_stack_name_free
    monkeypatch.setattr("app.modules.deploys.service.ensure_stack_name_free", both_look)
    monkeypatch.setattr("app.modules.deploys.work.DeploymentWork.deploy", no_build)
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)
    (refused,) = [answer for answer in asyncio.run(go()) if not isinstance(answer, str)]
    assert isinstance(refused, DockerEngineError) and refused.code == 409
    assert str(refused) == "The name 'same' is taken. Choose another name."
    assert asyncio.run(_reserved()) == ["same"]
