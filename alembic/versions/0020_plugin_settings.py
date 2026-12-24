"""plugins have settings, and a check counts how often it failed in a row

Revision ID: 0020_plugin_settings
Revises: 0019_router_requests
Create Date: 2026-12-24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0020_plugin_settings"
down_revision: str | None = "0019_router_requests"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A panel that started before this ran has made the table already.
    inspector = sa.inspect(op.get_bind())
    if "plugin_settings" not in inspector.get_table_names():
        op.create_table(
            "plugin_settings",
            sa.Column("tenant_id", sa.String(36), primary_key=True),
            sa.Column("plugin_key", sa.String(40), primary_key=True),
            sa.Column("values", sa.JSON, nullable=False),
        )
    if "failures" not in {c["name"] for c in inspector.get_columns("uptime_monitors")}:
        with op.batch_alter_table("uptime_monitors") as batch:
            batch.add_column(sa.Column("failures", sa.Integer, nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("uptime_monitors") as batch:
        batch.drop_column("failures")
    op.drop_table("plugin_settings")
