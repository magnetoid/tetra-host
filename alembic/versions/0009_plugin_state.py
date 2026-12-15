"""add plugin_state

Revision ID: 0009_plugin_state
Revises: 0008_service_kinds
Create Date: 2026-12-15

A new table only. ``create_all`` also creates it on boot, so it may already exist when
``alembic upgrade head`` runs; it is skipped then. No row means a plugin is on, so nothing
changes for anyone when this is applied.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009_plugin_state"
down_revision: str | None = "0008_service_kinds"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if "plugin_state" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "plugin_state",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("plugin_key", sa.String(40), nullable=False),
        sa.Column("tenant_id", sa.String(36), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("changed_by", sa.String(255), nullable=False, server_default=""),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "plugin_key", name="uq_plugin_state_tenant_key"),
    )


def downgrade() -> None:
    op.drop_table("plugin_state")
