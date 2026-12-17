"""hold team ids as text, as everything that refers to a team does

Revision ID: 0012_team_id_as_text
Revises: 0011_audit_team
Create Date: 2026-12-17

SQLite databases from before multi-tenancy have ``tenants.id`` as an INTEGER, and the columns that
refer to it as text. The ORM can't match 1 with '1', so a person had no team, and a new team with
its text id was refused. The table is built again as the model has it. Ids keep their value.

Downgrade is a no-op: the panel works with text ids only.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0012_team_id_as_text"
down_revision: str | None = "0011_audit_team"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW = "tenants_as_text"


def upgrade() -> None:
    bind = op.get_bind()
    columns = {c["name"]: c for c in sa.inspect(bind).get_columns("tenants")}
    if bind.dialect.name != "sqlite" or not isinstance(columns["id"]["type"], sa.Integer):
        return

    op.execute(sa.text(f"DROP TABLE IF EXISTS {NEW}"))  # from a run that stopped halfway
    op.create_table(
        NEW,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("slug", sa.String(100), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("plans.id"), nullable=True),
        sa.Column("is_platform_scope", sa.Boolean(), nullable=False),
        sa.Column("signup_ip", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    status = "status"
    if "is_active" in columns:  # its older name, which goes with this
        status = "CASE WHEN is_active = 0 AND status = 'active' THEN 'suspended' ELSE status END"
    # The copy opens a transaction, so the old table goes and the new one takes its name together.
    op.execute(sa.text(
        f"INSERT INTO {NEW} (id, name, slug, status, plan_id, is_platform_scope, signup_ip, "
        f"created_at, updated_at) SELECT CAST(id AS TEXT), name, slug, {status}, plan_id, "
        "is_platform_scope, signup_ip, created_at, COALESCE(updated_at, created_at) FROM tenants"
    ))
    op.execute(sa.text("DROP TABLE tenants"))
    op.execute(sa.text(f"ALTER TABLE {NEW} RENAME TO tenants"))
    op.create_index("ix_tenants_slug", "tenants", ["slug"], unique=True)


def downgrade() -> None:
    pass
