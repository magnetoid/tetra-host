"""A SQLite file gets its tables here, also one from before Alembic. PostgreSQL gets them from migrations alone
(`app/db/versions.py`). New columns go into a migration, not here."""

import logging
from uuid import uuid4

from sqlalchemy import Connection, inspect, text

import app.models  # noqa: F401 — registers every table
from app.db import versions
from app.db.base import Base

logger = logging.getLogger(__name__)


def bring_up(connection: Connection) -> None:
    Base.metadata.create_all(connection)
    _add_columns(connection)
    _suspended_from_before(connection)
    _stamp_when_new(connection)


def _stamp_when_new(connection: Connection) -> None:
    """Mark a database that predates Alembic as being at the current head.

    ``create_all`` above always materialises the *latest* model schema, so a
    database with no ``alembic_version`` table is by definition at ``head``. We
    record that (a plain "stamp") rather than replaying migration DDL, which
    would collide with the tables ``create_all`` just built. This runs for fresh
    dev/test databases and, once, for the existing production database on its
    next boot.

    Genuinely *new* migrations (revisions layered on the baseline) are applied
    at deploy time with ``alembic upgrade head`` — never here — so this stays a
    cheap, transaction-safe no-op on already-adopted databases. We read the head
    id from the Alembic ``ScriptDirectory`` (read-only, no engine/transaction of
    its own) so a fresh database created *after* new revisions exist is stamped
    at the true head, not a stale baseline.
    """
    inspector = inspect(connection)
    if "alembic_version" in inspector.get_table_names():
        return

    # Best-effort: the schema is already fully built by create_all above, so if
    # Alembic is unavailable or misconfigured we must NOT crash boot over the
    # bookkeeping stamp — log and carry on (a later deploy's `alembic upgrade
    # head`/next boot will reconcile). This runs on every startup.
    try:
        head = versions.newest()
    except Exception:  # missing files, config errors — all non-fatal
        logger.warning(
            "Alembic unavailable; skipping version stamp (schema is intact via create_all)",
            exc_info=True,
        )
        return
    if head is None:  # no revisions on disk — nothing to stamp
        return

    connection.execute(
        text(
            "CREATE TABLE alembic_version ("
            "version_num VARCHAR(32) NOT NULL, "
            "CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num))"
        )
    )
    connection.execute(
        text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
        {"v": head},
    )


def _add_columns(connection: Connection) -> None:
    """Legacy in-place migration for databases created before multi-tenancy.

    This only needs to do anything for pre-existing databases that are missing
    the tenant columns. On a freshly created schema the columns already exist
    and there are no legacy rows to backfill, so the default tenant/admin are
    seeded via the ORM in ``ensure_bootstrap_admin`` (which generates a proper
    UUID primary key). We must NOT raw-insert a tenant here: a raw INSERT
    bypasses the model's Python-side ``id`` default and violates the NOT NULL
    primary-key constraint.
    """
    inspector = inspect(connection)
    table_names = set(inspector.get_table_names())
    if "tenants" not in table_names or "admin_users" not in table_names:
        return

    def get_columns(table: str) -> set[str]:
        return {col["name"] for col in inspector.get_columns(table)}

    tenant_columns = get_columns("tenants")
    if "status" not in tenant_columns:
        connection.execute(text("ALTER TABLE tenants ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'active'"))
    if "is_platform_scope" not in tenant_columns:
        connection.execute(text("ALTER TABLE tenants ADD COLUMN is_platform_scope BOOLEAN NOT NULL DEFAULT 0"))

    admin_columns = get_columns("admin_users")
    added_tenant_id = "tenant_id" not in admin_columns
    if added_tenant_id:
        connection.execute(text("ALTER TABLE admin_users ADD COLUMN tenant_id VARCHAR(36)"))

    # --- Task 1.4: plan_id column on tenants ---
    # Re-inspect after any ALTERs above so our column set is fresh.
    tenant_columns = get_columns("tenants")
    if "plan_id" not in tenant_columns:
        connection.execute(text("ALTER TABLE tenants ADD COLUMN plan_id VARCHAR(36)"))

    # --- signup_ip column on tenants (per-IP pending-cap anti-abuse) ---
    tenant_columns = get_columns("tenants")
    if "signup_ip" not in tenant_columns:
        connection.execute(text("ALTER TABLE tenants ADD COLUMN signup_ip VARCHAR(64)"))

    # --- Task 1.4: role column on admin_users ---
    admin_columns = get_columns("admin_users")
    if "role" not in admin_columns:
        connection.execute(text("ALTER TABLE admin_users ADD COLUMN role VARCHAR(20) DEFAULT 'owner'"))

    # --- ADR 0009: Cloudflare custom-hostname id on domains ---
    if "domains" in table_names:
        domain_columns = get_columns("domains")
        if "cf_hostname_id" not in domain_columns:
            connection.execute(
                text("ALTER TABLE domains ADD COLUMN cf_hostname_id VARCHAR(64) NOT NULL DEFAULT ''")
            )

    # --- Preview environments: previews flag on deploy_hooks ---
    if "deploy_hooks" in table_names:
        hook_columns = get_columns("deploy_hooks")
        if "previews" not in hook_columns:
            connection.execute(
                text("ALTER TABLE deploy_hooks ADD COLUMN previews BOOLEAN NOT NULL DEFAULT 1")
            )

    # --- Task 3.1: allocation columns on tenant_resources ---
    if "tenant_resources" in table_names:
        tr_columns = get_columns("tenant_resources")
        if "cpu_millicores" not in tr_columns:
            connection.execute(text("ALTER TABLE tenant_resources ADD COLUMN cpu_millicores INTEGER"))
        if "mem_mb" not in tr_columns:
            connection.execute(text("ALTER TABLE tenant_resources ADD COLUMN mem_mb INTEGER"))
        if "disk_mb" not in tr_columns:
            connection.execute(text("ALTER TABLE tenant_resources ADD COLUMN disk_mb INTEGER"))

    # Only backfill when we just introduced the tenant_id column on a legacy
    # database that already has admins predating multi-tenancy. A freshly
    # created schema short-circuits here and lets the ORM bootstrap seed.
    if not added_tenant_id:
        return

    orphaned = connection.execute(
        text("SELECT COUNT(*) FROM admin_users WHERE tenant_id IS NULL OR tenant_id = ''")
    ).scalar() or 0
    if not orphaned:
        return

    tenant_row = connection.execute(text("SELECT id FROM tenants LIMIT 1")).first()
    if tenant_row is None:
        tenant_id = str(uuid4())
        connection.execute(
            text(
                """
                INSERT INTO tenants (id, name, slug, status, is_platform_scope, created_at, updated_at)
                VALUES (:id, :name, :slug, :status, :is_platform_scope, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                """
            ),
            {
                "id": tenant_id,
                "name": "Cloud Industry",
                "slug": "cloud-industry",
                "status": "active",
                "is_platform_scope": True,
            },
        )
    else:
        tenant_id = tenant_row[0]

    connection.execute(
        text("UPDATE admin_users SET tenant_id = :tenant_id WHERE tenant_id IS NULL OR tenant_id = ''"),
        {"tenant_id": tenant_id},
    )


def _suspended_from_before(connection: Connection) -> None:
    """The first panel kept ``is_active`` where ``status`` is now."""
    if "is_active" in {column["name"] for column in inspect(connection).get_columns("tenants")}:
        connection.execute(
            text("UPDATE tenants SET status='suspended' WHERE is_active = 0 AND status='active'")
        )
