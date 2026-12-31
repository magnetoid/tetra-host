"""The rows that every start makes sure of: the plans, the platform's team and a platform admin. Written with the
models, so that SQLite and PostgreSQL both take them. All of it can run again and again."""

import logging

from sqlalchemy import Connection, func, insert, select, update

from app.config import get_settings
from app.models import AdminUser, Plan, Tenant, TenantResource
from app.models.admin import ROLE_PLATFORM_ADMIN
from app.models.tenant_resource import RESOURCE_TYPE_APP

logger = logging.getLogger(__name__)

_PLANS = [
    {
        "key": "free",
        "name": "Free",
        "max_apps": 1,
        "max_domains": 0,
        "max_mailboxes": 1,
        "mail_storage_mb": 1024,
        "cpu_millicores": 500,
        "mem_mb": 512,
        "disk_mb": 2048,
        "sort_order": 0,
    },
    {
        "key": "pro",
        "name": "Pro",
        "max_apps": 10,
        "max_domains": 5,
        "max_mailboxes": 25,
        "mail_storage_mb": 25600,
        "cpu_millicores": 8000,
        "mem_mb": 8192,
        "disk_mb": 40960,
        "sort_order": 1,
    },
    {
        "key": "business",
        "name": "Business",
        "max_apps": 50,
        "max_domains": 25,
        "max_mailboxes": 200,
        "mail_storage_mb": 204800,
        "cpu_millicores": 40000,
        "mem_mb": 65536,
        "disk_mb": 409600,
        "sort_order": 2,
    },
]


def make_sure(connection: Connection) -> None:
    _plans(connection)
    _limits_of_apps(connection)
    _platform(connection)


def _change(model):
    """An update that leaves the time of the last change alone: nobody changed anything."""
    return update(model).values(updated_at=model.updated_at)


def _plans(connection: Connection) -> None:
    there = set(connection.scalars(select(Plan.key)))
    for plan in _PLANS:
        if plan["key"] not in there:
            connection.execute(insert(Plan).values(**plan))


def _limits_of_apps(connection: Connection) -> None:
    """For apps from before a plan had limits."""
    settings = get_settings()
    connection.execute(
        _change(TenantResource)
        .where(TenantResource.resource_type == RESOURCE_TYPE_APP, TenantResource.cpu_millicores.is_(None))
        .values(
            cpu_millicores=settings.default_app_cpu_millicores,
            mem_mb=settings.default_app_mem_mb,
            disk_mb=settings.default_app_disk_mb,
        )
    )


def _platform(connection: Connection) -> None:
    free = select(Plan.id).where(Plan.key == "free").scalar_subquery()
    connection.execute(_change(Tenant).where(Tenant.plan_id.is_(None)).values(plan_id=free))

    platform_admins = select(AdminUser.id).where(AdminUser.role == ROLE_PLATFORM_ADMIN)
    made_by_us = select(Tenant.id).where(Tenant.signup_ip.is_(None))

    # Role backfill for databases from before roles: set bootstrap admin email to
    # platform_admin. The configured bootstrap identity is the ONLY email this backfill will
    # ever elevate, and only while there is no platform admin: later, a customer who got hold
    # of the address must not be handed the panel by a restart.
    if connection.scalar(platform_admins.limit(1)) is None:
        bootstrap_email = get_settings().admin_bootstrap_email.strip().lower()
        connection.execute(
            _change(AdminUser)
            .where(func.lower(AdminUser.email) == bootstrap_email, AdminUser.tenant_id.in_(made_by_us))
            .values(role=ROLE_PLATFORM_ADMIN)
        )

    # Mark a platform admin's tenant as platform-scope. The legacy/platform tenant
    # (which owns all pre-multi-tenancy global resources) must fall open in the
    # fail-closed isolation filter, or its admin would see an empty panel. This covers
    # production tenants whose slug isn't 'default' (e.g. 'cloud-industry').
    #
    # `signup_ip IS NULL` is the load-bearing guard. is_platform_scope makes
    # TenantResourceFilter._fall_open() return True, i.e. that tenant reads EVERY other
    # tenant's resources — so it must never be reachable from the public signup path.
    # `POST /api/v1/auth/signup` always stamps signup_ip (falling back to the literal
    # "unknown"), so a NULL there means the tenant was created by the platform, never by
    # an anonymous visitor. Operator- and bootstrap-created tenants keep the old
    # behaviour; a self-serve tenant can no longer be opened even if a platform_admin
    # row somehow ends up in it.
    #
    # Runs AFTER the role backfill and BEFORE the promotion below, so the promotion sees
    # accurate scope flags. Idempotent.
    connection.execute(
        _change(Tenant)
        .where(
            Tenant.signup_ip.is_(None),
            Tenant.id.in_(select(AdminUser.tenant_id).where(AdminUser.role == ROLE_PLATFORM_ADMIN)),
        )
        .values(is_platform_scope=True)
    )

    # An old database whose platform team isn't marked yet: it is the default tenant. Where
    # there is a platform team, one called `default` is a customer.
    if connection.scalar(select(Tenant.id).where(Tenant.is_platform_scope.is_(True)).limit(1)) is None:
        connection.execute(
            _change(Tenant)
            .where(Tenant.slug == "default", Tenant.signup_ip.is_(None))
            .values(is_platform_scope=True)
        )

    # Ensure at least one platform_admin exists; if none, promote the oldest admin
    # THAT ALREADY BELONGS TO A PLATFORM-SCOPE TENANT.
    #
    # The tenant-scope restriction is load-bearing. Without it, this promoted "the
    # oldest admin_user" outright — and on a self-serve panel with no seeded bootstrap
    # admin, the oldest admin_user is the FIRST PERSON TO SIGN UP. Every restart then
    # handed an unvetted stranger platform_admin. A self-serve tenant is created with
    # is_platform_scope=False and nothing above can flip it, so the candidate pool here
    # can only ever contain genuine platform staff.
    #
    # If no candidate exists we intentionally promote NOBODY and log it: a panel with
    # no administrator is recoverable (set ADMIN_BOOTSTRAP_PASSWORD and restart);
    # a panel that hands admin to an anonymous signup is not.
    if connection.scalar(platform_admins.limit(1)) is None:
        oldest = connection.scalar(
            select(AdminUser.id)
            .join(Tenant, Tenant.id == AdminUser.tenant_id)
            .where(Tenant.is_platform_scope.is_(True))
            .order_by(AdminUser.created_at)
            .limit(1)
        )
        if oldest is not None:
            connection.execute(
                _change(AdminUser).where(AdminUser.id == oldest).values(role=ROLE_PLATFORM_ADMIN)
            )
        else:
            logger.warning(
                "no platform admin exists and no platform-scope admin was eligible for "
                "promotion; set ADMIN_BOOTSTRAP_EMAIL/ADMIN_BOOTSTRAP_PASSWORD and restart "
                "to seed one (refusing to promote a self-serve signup)"
            )
