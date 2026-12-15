"""what a deployment is, its steps, and the settings of an app

Revision ID: 0010_deployment_details
Revises: 0009_plugin_state
Create Date: 2026-12-15

Deployments from before this keep empty values: nobody knows their message, author or steps.
``create_all`` creates ``app_settings`` on boot, so it may already exist.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010_deployment_details"
down_revision: str | None = "0009_plugin_state"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEPLOYMENT_COLUMNS = (
    ("kind", sa.String(20), {"nullable": False, "server_default": "deployment"}),
    ("commit_message", sa.String(300), {"nullable": False, "server_default": ""}),
    ("commit_author", sa.String(120), {"nullable": False, "server_default": ""}),
    ("started_by", sa.String(255), {"nullable": False, "server_default": ""}),
    ("steps", sa.JSON(), {"nullable": False, "server_default": "[]"}),
    ("live_at", sa.DateTime(timezone=True), {"nullable": True}),
    ("removed_at", sa.DateTime(timezone=True), {"nullable": True}),
)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    missing = [c for c in DEPLOYMENT_COLUMNS if c[0] not in _columns("deployments")]
    if missing:
        with op.batch_alter_table("deployments") as batch:
            for name, kind, options in missing:
                batch.add_column(sa.Column(name, kind, **options))
    if "main_app_id" not in _columns("environments"):
        with op.batch_alter_table("environments") as batch:
            batch.add_column(
                sa.Column("main_app_id", sa.String(36), nullable=False, server_default="")
            )
    if "app_settings" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "app_settings",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("tenant_id", sa.String(36), nullable=False),
            sa.Column("project", sa.String(120), nullable=False),
            sa.Column("repository", sa.String(500), nullable=False, server_default=""),
            sa.Column("branch", sa.String(120), nullable=False, server_default=""),
            sa.Column("folder", sa.String(255), nullable=False, server_default=""),
            sa.Column("build_command", sa.String(500), nullable=False, server_default=""),
            sa.Column("start_command", sa.String(500), nullable=False, server_default=""),
            sa.Column("health_path", sa.String(255), nullable=False, server_default=""),
            sa.Column("health_seconds", sa.Integer(), nullable=False, server_default="60"),
            sa.UniqueConstraint("tenant_id", "project", name="uq_app_settings_tenant_project"),
        )


def downgrade() -> None:
    op.drop_table("app_settings")
    with op.batch_alter_table("environments") as batch:
        batch.drop_column("main_app_id")
    with op.batch_alter_table("deployments") as batch:
        for name, _, _ in reversed(DEPLOYMENT_COLUMNS):
            batch.drop_column(name)
