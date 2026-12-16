"""which team an audit event belongs to

Revision ID: 0011_audit_team
Revises: 0010_deployment_details
Create Date: 2026-12-16

Events from before this keep no team, and stay visible to platform admins only.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0011_audit_team"
down_revision: str | None = "0010_deployment_details"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEX = "ix_audit_events_tenant_id"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "tenant_id" not in {c["name"] for c in inspector.get_columns("audit_events")}:
        with op.batch_alter_table("audit_events") as batch:
            batch.add_column(sa.Column("tenant_id", sa.String(36), nullable=True))
    if INDEX not in {i["name"] for i in inspector.get_indexes("audit_events")}:
        op.create_index(INDEX, "audit_events", ["tenant_id"])


def downgrade() -> None:
    op.drop_index(INDEX, "audit_events")
    with op.batch_alter_table("audit_events") as batch:
        batch.drop_column("tenant_id")
