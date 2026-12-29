"""QuotaService — per-tenant usage accounting and atomic app-slot reservation.

Atomicity design
----------------
The ``check_and_reserve`` method must be race-free: two concurrent installs for
the same tenant must not both pass the ``max_apps`` check. Whoever counts the apps
therefore waits first for the one before to commit (``wait_turn``).

It is one turn for all tenants, because they share the names of their apps too.

On **PostgreSQL** that is a *transaction-scoped advisory lock*.
``pg_advisory_xact_lock`` blocks until the previous holder commits or rolls back,
and the lock is automatically released at end-of-transaction — no manual unlock
required.

**SQLite** has only the write lock of the whole database, and takes it at the first
write, not when something is read.  So the turn starts with a write that changes
nothing.  Everybody else's writes wait until the caller commits: commit soon.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Deployment, Plan, Tenant, TenantResource
from app.models.deployment import STATUS_BUILDING, STATUS_QUEUED
from app.models.tenant_resource import PROVIDER_DOCKER, RESOURCE_TYPE_APP
from app.services.docker_engine import DockerEngineError
from app.services.stack_names import another_waits, name_holder, taken

# The set of Deployment statuses that represent an in-flight (slot-consuming) build.
_INFLIGHT_STATUSES = (STATUS_QUEUED, STATUS_BUILDING)

# Fallback max_apps when neither the tenant's plan nor the "free" plan row exists.
# Must match the seeded Free plan's max_apps column default (Plan.max_apps default=1).
DEFAULT_FREE_MAX_APPS: int = 1


@dataclass
class Allocation:
    """Resource allocation to record alongside a new app reservation."""

    cpu_millicores: int
    mem_mb: int
    disk_mb: int


class QuotaExceeded(Exception):
    """Raised when a requested action would exceed the tenant's plan quota.

    Attributes
    ----------
    error:  Machine-readable error tag (always ``"quota_exceeded"``).
    reason: Which limit was hit — ``"apps"`` for the app-count check.
    limit:  The plan's cap.
    used:   How many slots are currently in use.
    """

    error: str = "quota_exceeded"

    def __init__(self, *, reason: str, limit: int, used: int) -> None:
        self.error = "quota_exceeded"
        self.reason = reason
        self.limit = limit
        self.used = used
        super().__init__(f"Quota exceeded: {reason} (used={used}, limit={limit})")


@dataclass(frozen=True)
class MailUsage:
    """A team's mail against its plan. Storage counts what is given to each mailbox."""

    mailboxes_used: int
    mailboxes_limit: int
    storage_mb_used: int
    storage_mb_limit: int
    unlimited: bool = False


def format_gb(mb: int) -> str:
    """1024 → "1 GB", 1536 → "1.5 GB"."""
    return f"{mb / 1024:.1f}".removesuffix(".0") + " GB"


class QuotaService:
    """Per-tenant usage accounting and atomic reservation."""

    def __init__(self, session: AsyncSession, tenant_id: str) -> None:
        self._session = session
        self._tenant_id = tenant_id

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _count_apps(self) -> int:
        """Return current app-slot consumption, counting each distinct project once.

        TenantResource app rows are the authoritative set.  An in-flight Deployment
        is counted ONLY when its ``project`` is NOT already covered by a TenantResource
        reservation for this tenant, so a redeploy (reservation + active build for the
        same project) is never double-counted.
        """
        # Step 1: collect the set of project identifiers already reserved.
        reserved_ids_stmt = select(TenantResource.external_id).where(
            TenantResource.tenant_id == self._tenant_id,
            TenantResource.resource_type == RESOURCE_TYPE_APP,
        )
        reserved_rows = (await self._session.execute(reserved_ids_stmt)).scalars().all()
        reserved_ids: list[str] = list(reserved_rows)
        resource_count: int = len(reserved_ids)

        # Step 2: count in-flight Deployments whose project is NOT already reserved.
        deployment_stmt = select(func.count()).where(
            Deployment.tenant_id == self._tenant_id,
            Deployment.status.in_(_INFLIGHT_STATUSES),
        )
        if reserved_ids:
            deployment_stmt = deployment_stmt.where(
                Deployment.project.not_in(reserved_ids)
            )
        deployment_count: int = (await self._session.scalar(deployment_stmt)) or 0

        return resource_count + deployment_count

    async def _is_platform_scope(self) -> bool:
        """The platform-scope tenant is the operator (it runs the platform, not a
        billed customer), so it is exempt from per-plan resource quotas."""
        tenant = await self._session.get(Tenant, self._tenant_id)
        return bool(tenant and tenant.is_platform_scope)

    async def _resolve_plan(self) -> Plan | None:
        """Resolve the tenant's Plan, falling back to the seeded free plan."""
        tenant = await self._session.get(Tenant, self._tenant_id)
        plan: Plan | None = None
        if tenant and tenant.plan_id:
            plan = await self._session.get(Plan, tenant.plan_id)
        if plan is None:
            plan = await self._session.scalar(select(Plan).where(Plan.key == "free"))
        return plan

    async def mail_usage(self, *, mailboxes_used: int, storage_mb_used: int) -> MailUsage:
        """The team's mail against its plan. The counts come from the caller (Mailcow)."""
        if await self._is_platform_scope():
            return MailUsage(mailboxes_used, 0, storage_mb_used, 0, unlimited=True)
        plan = await self._resolve_plan()
        return MailUsage(
            mailboxes_used,
            plan.max_mailboxes if plan else 0,
            storage_mb_used,
            plan.mail_storage_mb if plan else 0,
        )

    @staticmethod
    def check_mail(usage: MailUsage, *, add_mailboxes: int = 0, add_storage_mb: int = 0) -> None:
        """Refuse what would go past the plan. Lowering or keeping is always allowed, so a team
        over a new limit keeps what it has."""
        if usage.unlimited:
            return
        if add_mailboxes > 0 and usage.mailboxes_used + add_mailboxes > usage.mailboxes_limit:
            raise QuotaExceeded(
                reason=(
                    f"Your plan allows {usage.mailboxes_limit} mailboxes and you have "
                    f"{usage.mailboxes_used}. Remove one, or ask for a larger plan."
                ),
                limit=usage.mailboxes_limit,
                used=usage.mailboxes_used,
            )
        if add_storage_mb > 0 and usage.storage_mb_used + add_storage_mb > usage.storage_mb_limit:
            raise QuotaExceeded(
                reason=(
                    f"Your plan allows {format_gb(usage.storage_mb_limit)} of mail and "
                    f"{format_gb(usage.storage_mb_used)} is given to mailboxes. Choose a smaller size, "
                    "or ask for a larger plan."
                ),
                limit=usage.storage_mb_limit,
                used=usage.storage_mb_used,
            )

    async def _resolve_max_apps(self) -> int:
        """Resolve max_apps from the tenant's plan, falling back to the free plan."""
        plan = await self._resolve_plan()
        if plan is None:
            # Absolute last resort: use the module-level constant (matches the seeded Free plan).
            return DEFAULT_FREE_MAX_APPS
        return plan.max_apps

    async def plan_allocation(self) -> Allocation:
        """Per-app resource allocation derived from the tenant's plan.

        A plan's ``cpu_millicores``/``mem_mb``/``disk_mb`` columns are the
        tenant's *total* budget; each app gets a fair share (total ÷ max_apps),
        never below the global per-app defaults — so a larger plan tier grants
        larger containers while no app is ever starved below the baseline. These
        values are stored on the reservation row and read back at build time by
        the deploy engine (``deploys/taking_over.py``), so the
        plan tier now sizes the real cgroup caps, not just the app count.

        Disk has no cgroup analogue in the compose/Docker path, so ``disk_mb``
        remains advisory (recorded for accounting, not enforced).
        """
        cfg = get_settings()
        defaults = Allocation(
            cpu_millicores=cfg.default_app_cpu_millicores,
            mem_mb=cfg.default_app_mem_mb,
            disk_mb=cfg.default_app_disk_mb,
        )
        plan = await self._resolve_plan()
        if plan is None:
            return defaults
        share = max(plan.max_apps, 1)
        return Allocation(
            cpu_millicores=max(defaults.cpu_millicores, plan.cpu_millicores // share),
            mem_mb=max(defaults.mem_mb, plan.mem_mb // share),
            disk_mb=max(defaults.disk_mb, plan.disk_mb // share),
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def wait_turn(self) -> None:
        """Wait until nobody else is adding or taking back an app, of any tenant. Holds until
        the caller's transaction ends, so what is read after it stays true until then."""
        if self._session.get_bind().dialect.name == "postgresql":
            await self._session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext('tetra-apps'))")
            )
            return
        await self._session.execute(
            update(Tenant)
            .where(Tenant.id == self._tenant_id)
            .values(name=Tenant.name, updated_at=Tenant.updated_at)
            .execution_options(synchronize_session=False)
        )

    async def usage(self) -> dict[str, int]:
        """Return current resource usage for this tenant.

        Returns
        -------
        dict with keys: ``apps``, ``cpu_millicores``, ``mem_mb``, ``disk_mb``.

        *apps* = count of TenantResource rows with resource_type=app
               + count of Deployment rows in {queued, building}.

        CPU/mem/disk are summed over the TenantResource app rows; NULL columns
        are coalesced in Python to the configured per-app defaults.
        """
        cfg = get_settings()

        # --- app count (TenantResource + in-flight Deployments) ---
        apps = await self._count_apps()

        # --- resource sums (only from committed TenantResource rows) ---
        rows_stmt = select(
            TenantResource.cpu_millicores,
            TenantResource.mem_mb,
            TenantResource.disk_mb,
        ).where(
            TenantResource.tenant_id == self._tenant_id,
            TenantResource.resource_type == RESOURCE_TYPE_APP,
        )
        rows = (await self._session.execute(rows_stmt)).all()

        total_cpu = sum((row.cpu_millicores or cfg.default_app_cpu_millicores) for row in rows)
        total_mem = sum((row.mem_mb or cfg.default_app_mem_mb) for row in rows)
        total_disk = sum((row.disk_mb or cfg.default_app_disk_mb) for row in rows)

        return {
            "apps": apps,
            "cpu_millicores": total_cpu,
            "mem_mb": total_mem,
            "disk_mb": total_disk,
        }

    async def check_and_reserve(
        self,
        project: str,
        allocation: Allocation,
        display_name: str,
    ) -> None:
        """Atomically check the app-count quota and, if OK, reserve a slot.

        Steps (all within the caller's session/transaction):
        1. Wait for the turn (``wait_turn``).
        2. Check that the name is still free. Callers did that too, but before the lock.
        3. Read the current app count under the lock.
        4. Resolve the tenant's plan max_apps.
        5. If ``current + 1 > max_apps`` → raise ``QuotaExceeded``.
        6. Else insert a TenantResource reservation row and flush it.

        CPU/mem/disk limits are NOT enforced — the allocation is recorded for
        bookkeeping only, per the task spec.

        Raises
        ------
        QuotaExceeded
            When adding one more app would exceed the plan's ``max_apps``.
        DockerEngineError
            409 when somebody else took the name in the meantime.
        """
        # Step 1: acquire lock first, before reading.
        await self.wait_turn()

        # Step 2: two teams with one name would share one stack, address and volumes.
        if await name_holder(self._session, project) is not None or await another_waits(self._session, self._tenant_id, project):
            raise DockerEngineError(message=taken(project), code=409)

        # Step 3: read the count under the lock.
        current_apps = await self._count_apps()

        # Step 4+5: resolve plan limit and enforce — UNLESS this is the
        # platform-scope operator tenant, which runs the platform and is exempt.
        if not await self._is_platform_scope():
            max_apps = await self._resolve_max_apps()
            if current_apps + 1 > max_apps:
                raise QuotaExceeded(reason="apps", limit=max_apps, used=current_apps)

        # Step 6: insert reservation (flushed, not yet committed — caller's tx).
        reservation = TenantResource(
            tenant_id=self._tenant_id,
            provider=PROVIDER_DOCKER,
            resource_type=RESOURCE_TYPE_APP,
            external_id=project,
            display_name=display_name,
            cpu_millicores=allocation.cpu_millicores,
            mem_mb=allocation.mem_mb,
            disk_mb=allocation.disk_mb,
        )
        self._session.add(reservation)
        await self._session.flush()

    async def release(self, project: str) -> None:
        """Delete the TenantResource reservation for *project* (failed-build cleanup).

        Parameters
        ----------
        project:
            The ``external_id`` of the TenantResource row to delete.
        """
        stmt = delete(TenantResource).where(
            TenantResource.tenant_id == self._tenant_id,
            TenantResource.external_id == project,
            TenantResource.resource_type == RESOURCE_TYPE_APP,
        )
        await self._session.execute(stmt)
        await self._session.flush()
