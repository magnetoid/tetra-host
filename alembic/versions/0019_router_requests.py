"""requests are counted from the router's log

Revision ID: 0019_router_requests
Revises: 0018_analytics
Create Date: 2026-12-24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0019_router_requests"
down_revision: str | None = "0018_analytics"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A panel that started before this ran has made the tables already.
    there = set(sa.inspect(op.get_bind()).get_table_names())
    if "app_requests" not in there:
        op.create_table(
            "app_requests",
            sa.Column("site_id", sa.String(32), primary_key=True),
            sa.Column("hour", sa.Integer, primary_key=True, autoincrement=False),
            sa.Column("requests", sa.BigInteger, nullable=False),
            sa.Column("robots", sa.BigInteger, nullable=False),
            sa.Column("failed", sa.BigInteger, nullable=False),
            sa.Column("bytes", sa.BigInteger, nullable=False),
        )
    if "router_log_place" not in there:
        op.create_table(
            "router_log_place",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("read_to", sa.String(40), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("router_log_place")
    op.drop_table("app_requests")
