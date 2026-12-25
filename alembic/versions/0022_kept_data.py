"""the data that removed apps leave on the server

Revision ID: 0022_kept_data
Revises: 0021_backups
Create Date: 2026-12-24

One new table. Nothing that exists is changed.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0022_kept_data"
down_revision: str | None = "0021_backups"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The app makes missing tables when it starts, so it may be there already.
    if "kept_data" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "kept_data",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False, server_default="", index=True),
        sa.Column("stack", sa.String(255), nullable=False, unique=True),
        sa.Column("environment_id", sa.String(36), nullable=False, server_default="", index=True),
        sa.Column("volumes", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("kept_data")
