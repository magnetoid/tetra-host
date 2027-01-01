"""Analytics: countries, devices, speed, and the sums of finished days.

Revision ID: 0034_analytics_sums
Revises: 0033_variables_seen
"""

import sqlalchemy as sa

from alembic import op

revision = "0034_analytics_sums"
down_revision = "0033_variables_seen"
branch_labels = None
depends_on = None

STEPS = ("ms_100", "ms_300", "ms_1000", "ms_3000", "ms_more")


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    # A new database gets its tables from the models before it is stamped.
    there = _columns("page_views")
    for name, length in (("country", 2), ("device", 10)):
        if name not in there:
            op.add_column("page_views", sa.Column(name, sa.String(length), nullable=False, server_default=""))
    there = _columns("app_requests")
    for name in STEPS:
        if name not in there:
            op.add_column("app_requests", sa.Column(name, sa.BigInteger(), nullable=False, server_default="0"))
    tables = sa.inspect(op.get_bind()).get_table_names()
    if "analytics_days" not in tables:
        op.create_table(
            "analytics_days",
            sa.Column("site_id", sa.String(32), primary_key=True),
            sa.Column("day", sa.Integer(), primary_key=True, autoincrement=False),
            *(sa.Column(name, sa.BigInteger(), nullable=False)
              for name in ("pageviews", "visitors", "visits", "bounces", "seconds")),
        )
    if "analytics_sums" not in tables:
        op.create_table(
            "analytics_sums",
            sa.Column("site_id", sa.String(32), primary_key=True),
            sa.Column("kind", sa.String(10), primary_key=True),
            sa.Column("hour", sa.Integer(), primary_key=True, autoincrement=False),
            sa.Column("name", sa.String(510), primary_key=True),
            sa.Column("count", sa.BigInteger(), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("analytics_sums")
    op.drop_table("analytics_days")
    with op.batch_alter_table("app_requests") as batch:
        for name in STEPS:
            batch.drop_column(name)
    with op.batch_alter_table("page_views") as batch:
        batch.drop_column("device")
        batch.drop_column("country")
