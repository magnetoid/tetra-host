"""buckets and AI keys belong to a project

Revision ID: 0015_resource_projects
Revises: 0014_project_links
Create Date: 2026-12-22

``tenant_resources`` rows (R2 buckets, OpenRouter keys and the rest) get an optional project.
Existing rows keep none and are offered to the team's projects.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0015_resource_projects"
down_revision: str | None = "0014_project_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "project_id" not in {c["name"] for c in inspector.get_columns("tenant_resources")}:
        with op.batch_alter_table("tenant_resources") as batch:
            batch.add_column(sa.Column("project_id", sa.String(36), nullable=True))
            batch.create_index("ix_tenant_resources_project_id", ["project_id"])


def downgrade() -> None:
    with op.batch_alter_table("tenant_resources") as batch:
        batch.drop_index("ix_tenant_resources_project_id")
        batch.drop_column("project_id")
