"""what was being installed when the panel stopped

Revision ID: 0026_unfinished_installs
Revises: 0025_usage
Create Date: 2026-12-26

One new table. Nothing that exists is changed.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0026_unfinished_installs"
down_revision: str | None = "0025_usage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The app makes missing tables when it starts, so it may be there already.
    if "unfinished_installs" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "unfinished_installs",
        sa.Column("record_id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("unfinished_installs")
