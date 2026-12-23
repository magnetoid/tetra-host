"""visitors are counted by the panel itself

Revision ID: 0018_analytics
Revises: 0017_ai_app_keys
Create Date: 2026-12-23
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0018_analytics"
down_revision: str | None = "0017_ai_app_keys"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A panel that started before this ran has made the tables already.
    there = set(sa.inspect(op.get_bind()).get_table_names())
    if "analytics_sites" not in there:
        op.create_table(
            "analytics_sites",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("tenant_id", sa.String(36), nullable=False),
            sa.Column("project", sa.String(120), nullable=False),
            sa.UniqueConstraint("tenant_id", "project", name="uq_analytics_sites_tenant_project"),
        )
    if "page_views" not in there:
        op.create_table(
            "page_views",
            sa.Column(
                "id", sa.BigInteger().with_variant(sa.Integer, "sqlite"),
                primary_key=True, autoincrement=True,
            ),
            sa.Column("site_id", sa.String(32), nullable=False),
            sa.Column("at", sa.BigInteger, nullable=False),
            sa.Column("path", sa.String(500), nullable=False),
            sa.Column("referrer", sa.String(255), nullable=False),
            sa.Column("visitor", sa.String(32), nullable=False),
        )
        op.create_index("ix_page_views_site_at", "page_views", ["site_id", "at"])
    if "analytics_secret" not in there:
        op.create_table(
            "analytics_secret",
            sa.Column("id", sa.Integer, primary_key=True),
            sa.Column("day", sa.String(10), nullable=False),
            sa.Column("secret", sa.String(64), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("analytics_secret")
    op.drop_table("page_views")
    op.drop_table("analytics_sites")
