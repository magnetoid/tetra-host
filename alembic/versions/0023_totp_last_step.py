"""a code from an authenticator app works once

Revision ID: 0023_totp_last_step
Revises: 0022_kept_data
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0023_totp_last_step"
down_revision: str | None = "0022_kept_data"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "totp_last_step" not in {c["name"] for c in inspector.get_columns("admin_users")}:
        with op.batch_alter_table("admin_users") as batch:
            batch.add_column(sa.Column("totp_last_step", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("admin_users") as batch:
        batch.drop_column("totp_last_step")
