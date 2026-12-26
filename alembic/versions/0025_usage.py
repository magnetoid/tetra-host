"""what apps use: memory, processor and disk

Revision ID: 0025_usage
Revises: 0024_map_places
Create Date: 2026-12-26

Three new tables. Nothing that exists is changed.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0025_usage"
down_revision: str | None = "0024_map_places"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.String(36), primary_key=True),
        sa.Column("at", sa.Integer(), primary_key=True, autoincrement=False, index=True),
        sa.Column("stack", sa.String(255), primary_key=True),
        sa.Column("samples", sa.Integer(), nullable=False),
        sa.Column("cpu", sa.BigInteger(), nullable=False),
        sa.Column("memory", sa.BigInteger(), nullable=False),
        sa.Column("memory_most", sa.BigInteger(), nullable=False),
    ]


def upgrade() -> None:
    # The app makes missing tables when it starts, so they may be there already.
    there = sa.inspect(op.get_bind()).get_table_names()
    if "usage_hours" not in there:
        op.create_table("usage_hours", *_columns())
    if "usage_days" not in there:
        op.create_table("usage_days", *_columns(), sa.Column("disk", sa.BigInteger(), nullable=True))


    if "usage_removed_traffic" not in there:
        op.create_table(
            "usage_removed_traffic",
            sa.Column("site_id", sa.String(32), primary_key=True),
            sa.Column("hour", sa.Integer(), primary_key=True, autoincrement=False),
            sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
            sa.Column("bytes", sa.BigInteger(), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("usage_removed_traffic")
    op.drop_table("usage_days")
    op.drop_table("usage_hours")
