"""Accounts as `tetra tenants` handles them: their state, people and resources."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.answers import TenantSummary, tenant_summary
from app.models import AdminUser, Tenant, TenantResource
from app.models.plan import Plan
from app.models.tenant import TENANT_ACTIVE, TENANT_PENDING, TENANT_REJECTED, TENANT_SUSPENDED
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.modules.auth.service import AuthService
from app.modules.platform_accounts.schemas import (
    TenantAdminCreateRequest,
    TenantResourceCreateRequest,
)
from app.services.account_mail import account_was_approved, account_was_refused
from app.services.audit import record
from app.services.docker_engine import sanitize_project_name
from app.services.placement import OF_THE_PANEL
from app.services.quota import QuotaService
from app.services.refusals import Refused
from app.services.stack_names import another_waits, is_cleared_away, is_reserved, name_holder

# What can be done with an account: the state it has to be in, and the one it gets.
_MOVES = {
    "approve": (TENANT_PENDING, TENANT_ACTIVE),
    "reject": (TENANT_PENDING, TENANT_REJECTED),
    "suspend": (TENANT_ACTIVE, TENANT_SUSPENDED),
    "reactivate": (TENANT_SUSPENDED, TENANT_ACTIVE),
}


class TenantsService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.auth = AuthService(session)

    async def create(self, name: str, slug: str, by: AdminUser) -> TenantSummary:
        slug = self.auth.normalize_slug(slug)
        if await self.auth.get_tenant_by_slug(slug) is not None:
            raise Refused("Tenant slug already exists.", 409)
        tenant = Tenant(name=name.strip(), slug=slug, status=TENANT_ACTIVE)
        self.session.add(tenant)
        await self.session.flush()
        record(self.session, by, "tenant.create", tenant.slug, tenant.name, account=tenant.id)
        return tenant_summary(tenant)

    async def all(self) -> list[TenantSummary]:
        rows = await self.session.execute(
            select(Tenant, Plan.key).outerjoin(Plan, Plan.id == Tenant.plan_id)
            .order_by(Tenant.created_at, Tenant.id)
        )
        return [tenant_summary(tenant, plan) for tenant, plan in rows]

    async def set_active(self, slug: str, active: bool, by: AdminUser) -> TenantSummary:
        """Whatever its state is now, and without a word to its people."""
        tenant = await self._tenant(slug)
        status = TENANT_ACTIVE if active else TENANT_SUSPENDED
        if tenant.status != status:
            tenant.status = status
            action = "tenant.activate" if active else "tenant.deactivate"
            record(self.session, by, action, tenant.slug, account=tenant.id)
            await self.session.flush()
        return tenant_summary(tenant)

    async def move(self, slug: str, action: str, admin: AdminUser) -> TenantSummary:
        tenant = await self._tenant(slug)
        before, after = _MOVES[action]
        if tenant.status != before:
            raise Refused(f"Cannot {action} a tenant in status '{tenant.status}'.", 409)
        tenant.status = after
        record(self.session, admin, f"tenant.{action}", tenant.slug, account=tenant.id)
        await self.session.flush()
        if action == "approve":
            await account_was_approved(self.session, tenant)
        elif action == "reject":
            await account_was_refused(self.session, tenant)
        plan = await self.session.get(Plan, tenant.plan_id) if tenant.plan_id else None
        return tenant_summary(tenant, plan.key if plan else "")

    async def add_admin(self, wanted: TenantAdminCreateRequest, by: AdminUser) -> AdminUser:
        tenant = await self._tenant(wanted.tenant_slug)
        email = self.auth.normalize_email(wanted.email)
        if await self.auth.get_admin_by_email(email) is not None:
            raise Refused("Admin email already exists.", 409)
        admin = AdminUser(
            tenant_id=tenant.id,
            email=email,
            full_name=wanted.full_name.strip(),
            password_hash=self.auth.hash_password(wanted.password),
            is_active=True,
        )
        self.session.add(admin)
        await self.session.flush()
        record(self.session, by, "tenant.admin_add", admin.email, admin.role, account=tenant.id)
        made = await self.auth.get_admin_by_id(admin.id)
        assert made is not None
        return made

    async def give(self, wanted: TenantResourceCreateRequest, by: AdminUser) -> TenantResource:
        """Something at a provider becomes this account's."""
        tenant = await self._tenant(wanted.tenant_slug)
        provider, kind = wanted.provider.strip().lower(), wanted.resource_type.strip().lower()
        external_id = wanted.external_id.strip()
        if (provider, kind) == (PROVIDER_DOCKER, RESOURCE_TYPE_APP):
            external_id = await self._app_to_give(tenant, external_id)
        if provider == "coolify":
            raise Refused("Coolify apps are no longer managed by the panel; import them with `tetra import`.")
        taken = await self.session.scalar(
            select(TenantResource).where(
                TenantResource.provider == provider,
                TenantResource.resource_type == kind,
                TenantResource.external_id == external_id,
            )
        )
        if taken is not None:
            raise Refused("Resource already assigned.", 409)
        resource = TenantResource(
            tenant_id=tenant.id, provider=provider, resource_type=kind, external_id=external_id,
            display_name=wanted.display_name.strip() or external_id,
        )
        self.session.add(resource)
        await self.session.flush()
        self._record_resource("tenant.resource_add", resource, by)
        await self.session.refresh(resource, attribute_names=["tenant"])
        return resource

    async def take(self, resource_id: str, by: AdminUser) -> None:
        """It isn't this account's any more. At the provider it stays."""
        resource = await self.session.get(TenantResource, resource_id)
        if resource is None:
            raise Refused("Resource assignment not found.", 404)
        self._record_resource("tenant.resource_remove", resource, by)
        await self.session.delete(resource)
        await self.session.flush()

    def _record_resource(self, action: str, resource: TenantResource, by: AdminUser) -> None:
        record(
            self.session, by, action, resource.display_name or resource.external_id,
            f"{resource.provider} {resource.resource_type}", account=resource.tenant_id,
        )

    async def _app_to_give(self, tenant: Tenant, typed: str) -> str:
        """The name Docker has for it. It may be a stack that the panel didn't start, so Docker isn't
        asked, but nobody may have it on record: whoever is given an app can stop and remove it."""
        name = sanitize_project_name(typed)
        if name != typed.strip().lower():
            raise Refused("The panel can't manage a stack of this name.", 422)
        if is_reserved(name) or is_cleared_away(name):
            raise Refused(OF_THE_PANEL, 422)
        await QuotaService(self.session, tenant.id).wait_turn()
        if await name_holder(self.session, name) is not None or await another_waits(
            self.session, tenant.id, name
        ):
            raise Refused("Resource already assigned.", 409)
        return name

    async def _tenant(self, slug: str) -> Tenant:
        tenant = await self.auth.get_tenant_by_slug(slug)
        if tenant is None:
            raise Refused("Tenant not found.", 404)
        return tenant
