"""Deploy keys: how a team reads a private repository.

Revision ID: 0031_deploy_keys
Revises: 0028_ai_app_sign_in
"""

import sqlalchemy as sa

from alembic import op

revision = "0031_deploy_keys"
down_revision = "0028_ai_app_sign_in"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A new database gets its tables from the models before it is stamped.
    if "deploy_keys" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "deploy_keys",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("repository", sa.String(510), nullable=False),
        sa.Column("state", sa.String(10), nullable=False, server_default="waiting"),
        sa.Column("public_key", sa.String(200), nullable=False),
        sa.Column("private_key", sa.Text(), nullable=False),
        sa.Column("host_key", sa.Text(), nullable=False, server_default=""),
        sa.Column("offered_host_key", sa.Text(), nullable=False, server_default=""),
        sa.Column("made_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "repository", "state", name="uq_deploy_keys_one_of_each"),
    )
    op.create_index("ix_deploy_keys_tenant_id", "deploy_keys", ["tenant_id"])


def downgrade() -> None:
    op.drop_table("deploy_keys")
