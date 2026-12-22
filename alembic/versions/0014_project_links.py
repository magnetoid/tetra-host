"""cron jobs and uptime checks belong to a project; uptime keeps its changes

Revision ID: 0014_project_links
Revises: 0013_plan_mail_limits
Create Date: 2026-12-21

Both belonged only to the team. Existing rows keep no project and are offered to the team's
projects. ``uptime_changes`` holds each change between up and down for 90 days, and
``counting_since`` says when a check was first checked, which outlasts those changes.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0014_project_links"
down_revision: str | None = "0013_plan_mail_limits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("uptime_monitors", "scheduled_jobs")


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table in TABLES:
        if "project_id" not in {c["name"] for c in inspector.get_columns(table)}:
            with op.batch_alter_table(table) as batch:
                batch.add_column(sa.Column("project_id", sa.String(36), nullable=True))
                batch.create_index(f"ix_{table}_project_id", ["project_id"])
    if "counting_since" not in {c["name"] for c in inspector.get_columns("uptime_monitors")}:
        with op.batch_alter_table("uptime_monitors") as batch:
            batch.add_column(sa.Column("counting_since", sa.DateTime(timezone=True), nullable=True))
    # The app makes missing tables when it starts, so it may be there already.
    if not inspector.has_table("uptime_changes"):
        op.create_table(
            "uptime_changes",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("monitor_id", sa.String(36), nullable=False, index=True),
            sa.Column("tenant_id", sa.String(36), nullable=False, index=True),
            sa.Column("status", sa.String(10), nullable=False),
            sa.Column("at", sa.DateTime(timezone=True), nullable=False, index=True),
        )


def downgrade() -> None:
    op.drop_table("uptime_changes")
    with op.batch_alter_table("uptime_monitors") as batch:
        batch.drop_column("counting_since")
    for table in TABLES:
        with op.batch_alter_table(table) as batch:
            batch.drop_index(f"ix_{table}_project_id")
            batch.drop_column("project_id")
