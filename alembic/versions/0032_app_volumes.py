"""Volumes: the folders that an app from Git keeps.

Revision ID: 0032_app_volumes
Revises: 0031_deploy_keys
"""

import sqlalchemy as sa

from alembic import op

revision = "0032_app_volumes"
down_revision = "0031_deploy_keys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A new database gets its tables from the models before it is stamped.
    if "app_volumes" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "app_volumes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("project", sa.String(255), nullable=False),
        sa.Column("name", sa.String(30), nullable=False),
        sa.Column("path", sa.String(200), nullable=False),
        sa.Column("attached", sa.Boolean(), nullable=False),
        sa.Column("used", sa.Boolean(), nullable=False),
        sa.Column("copying", sa.Boolean(), nullable=False),
        sa.Column("made_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "project", "name", name="uq_app_volumes_name"),
    )
    op.create_index("ix_app_volumes_tenant_id", "app_volumes", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("app_volumes")
