"""people can have a photo

Revision ID: 0016_admin_photo
Revises: 0015_resource_projects
Create Date: 2026-12-23

``admin_users.photo`` holds a small picture as a ``data:`` address. Existing people have none.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0016_admin_photo"
down_revision: str | None = "0015_resource_projects"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "photo" not in {c["name"] for c in inspector.get_columns("admin_users")}:
        with op.batch_alter_table("admin_users") as batch:
            batch.add_column(sa.Column("photo", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("admin_users") as batch:
        batch.drop_column("photo")
