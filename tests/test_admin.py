import asyncio
import os
import re

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.models import (
    Deployment,
    KeptData,
    ManagedDatabase,
    PreviewEnv,
    Tenant,
    TenantResource,
)
from tests.plugin_people import sign_in


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def test_admin_page_renders_for_authenticated_admin(authenticated_client):
    response = authenticated_client.get("/admin")
    assert response.status_code == 200
    assert "Admin Controls · Cloud Industry" in response.text
    assert "Admin Controls" in response.text
    assert "Provider readiness" in response.text


def test_mail_and_dns_pages_render_for_authenticated_admin(authenticated_client):
    mail_response = authenticated_client.get("/mail")
    dns_response = authenticated_client.get("/dns")
    assert mail_response.status_code == 200
    assert dns_response.status_code == 200
    assert "Mail Operations" in mail_response.text
    assert "DNS Operations" in dns_response.text


def test_admin_page_supports_tenant_creation(authenticated_client):
    page = authenticated_client.get("/admin")
    csrf_token = extract_csrf_token(page.text)

    response = authenticated_client.post(
        "/admin/tenants",
        data={
            "name": "Acme Hosting",
            "slug": "acme-hosting",
            "csrf_token": csrf_token,
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert "Acme Hosting" in response.text
    assert "acme-hosting" in response.text


def test_admin_page_supports_tenant_admin_creation(authenticated_client):
    page = authenticated_client.get("/admin")
    csrf_token = extract_csrf_token(page.text)
    tenant_response = authenticated_client.post(
        "/admin/tenants",
        data={
            "name": "Beta Tenant",
            "slug": "beta",
            "csrf_token": csrf_token,
        },
        follow_redirects=True,
    )
    assert tenant_response.status_code == 200

    page = authenticated_client.get("/admin")
    csrf_token = extract_csrf_token(page.text)
    response = authenticated_client.post(
        "/admin/admins",
        data={
            "tenant_slug": "beta",
            "email": "owner@beta.test",
            "full_name": "Beta Owner",
            "password": "beta-password",
            "csrf_token": csrf_token,
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert "owner@beta.test" in response.text
    assert "Beta Tenant" in response.text


def test_admin_page_supports_resource_assignment(authenticated_client):
    page = authenticated_client.get("/admin")
    csrf_token = extract_csrf_token(page.text)
    tenant_response = authenticated_client.post(
        "/admin/tenants",
        data={
            "name": "Gamma Tenant",
            "slug": "gamma",
            "csrf_token": csrf_token,
        },
        follow_redirects=True,
    )
    assert tenant_response.status_code == 200

    page = authenticated_client.get("/admin")
    csrf_token = extract_csrf_token(page.text)
    response = authenticated_client.post(
        "/admin/resources",
        data={
            "tenant_slug": "gamma",
            "provider": "docker",
            "resource_type": "app",
            "external_id": "app-gamma",
            "display_name": "Gamma App",
            "csrf_token": csrf_token,
        },
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert "Gamma App" in response.text
    assert "docker · app" in response.text


def test_admin_page_lists_all_tenants_and_supports_deactivation(authenticated_client):
    page = authenticated_client.get("/admin")
    csrf_token = extract_csrf_token(page.text)
    create_response = authenticated_client.post(
        "/admin/tenants",
        data={
            "name": "Delta Tenant",
            "slug": "delta",
            "csrf_token": csrf_token,
        },
        follow_redirects=True,
    )
    assert create_response.status_code == 200
    assert "Delta Tenant" in create_response.text

    page = authenticated_client.get("/admin")
    csrf_token = extract_csrf_token(page.text)
    deactivate_response = authenticated_client.post(
        "/admin/tenants/delta/deactivate",
        data={"csrf_token": csrf_token},
        follow_redirects=True,
    )
    assert deactivate_response.status_code == 200
    assert "Inactive" in deactivate_response.text

    page = authenticated_client.get("/admin")
    csrf_token = extract_csrf_token(page.text)
    reactivate_response = authenticated_client.post(
        "/admin/tenants/delta/activate",
        data={"csrf_token": csrf_token},
        follow_redirects=True,
    )
    assert reactivate_response.status_code == 200
    assert "Active" in reactivate_response.text


async def _names_that_somebody_has() -> None:
    """The team Harbor has an app, a preview, a database, kept data, and an app that never went live."""
    async with session_scope() as session:
        harbor = Tenant(name="Harbor", slug="harbor", status="active")
        session.add_all([harbor, Tenant(name="Lake", slug="lake", status="active")])
        await session.flush()
        session.add_all([
            TenantResource(
                tenant_id=harbor.id, provider="docker", resource_type="app", external_id="blog", display_name="blog",
            ),
            PreviewEnv(tenant_id=harbor.id, project="blog", branch="dev", preview_project="blog-git-dev", domain=""),
            ManagedDatabase(tenant_id=harbor.id, name="db", engine="postgres", version="16", project="tdb-0123456789ab"),
            KeptData(stack="old", tenant_id=harbor.id, volumes=["old_files"]),
            Deployment(tenant_id=harbor.id, project="soon", git_url="https://example.test/x.git", status="error", port=3000),
        ])


@pytest.mark.parametrize("way", ["page", "api"])
def test_a_name_that_somebody_has_cant_be_assigned(authenticated_client, way):
    asyncio.run(_names_that_somebody_has())
    client = authenticated_client

    def assign(name: str) -> bool:
        wanted = {
            "tenant_slug": "lake", "provider": "docker", "resource_type": "app", "external_id": name, "display_name": "An app",
        }
        if way == "api":
            headers = sign_in(client, os.environ["ADMIN_BOOTSTRAP_EMAIL"], os.environ["ADMIN_BOOTSTRAP_PASSWORD"])
            return client.post("/api/v1/tenant-resources", headers=headers, json=wanted).status_code == 200
        token = extract_csrf_token(client.get("/admin").text)
        answer = client.post("/admin/resources", data={**wanted, "csrf_token": token}, follow_redirects=False)
        return "success" in answer.headers["location"]

    theirs = ("blog", "Blog", "blog-git-dev", "tdb-0123456789ab", "old", "soon")
    # The panel's own beside an app, and one that would be another stack's name here.
    for name in (*theirs, "blog_domains", "blog_next-1234abcd", "shop_"):
        assert not assign(name), name
    # One that the panel didn't start, under the name that Docker has for it.
    assert assign("Wiki")

    async def lakes() -> list[str]:
        async with session_scope() as session:
            lake = await session.scalar(select(Tenant.id).where(Tenant.slug == "lake"))
            return list(await session.scalars(
                select(TenantResource.external_id).where(TenantResource.tenant_id == lake)
            ))

    assert asyncio.run(lakes()) == ["wiki"]
