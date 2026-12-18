"""mail limits on plans: how many mailboxes, and how much mail storage in all

Revision ID: 0013_plan_mail_limits
Revises: 0012_team_id_as_text
Create Date: 2026-12-18

Mail runs on one Mailcow shared by every team, so a plan says how much of it a team may use.
The built-in plans get their limits; any other plan gets 0 and 0, which means no mail, as
``max_domains`` 0 means no domains. Teams over a new limit keep what they have.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0013_plan_mail_limits"
down_revision: str | None = "0012_team_id_as_text"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = ("max_mailboxes", "mail_storage_mb")
BUILT_IN = {"free": (1, 1024), "pro": (25, 25600), "business": (200, 204800)}


def upgrade() -> None:
    present = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("plans")}
    with op.batch_alter_table("plans") as batch:
        for column in COLUMNS:
            if column not in present:
                batch.add_column(sa.Column(column, sa.Integer(), nullable=False, server_default="0"))
    for key, (mailboxes, storage_mb) in BUILT_IN.items():
        op.execute(
            sa.text(
                "UPDATE plans SET max_mailboxes = :mailboxes, mail_storage_mb = :storage_mb WHERE key = :key"
            ).bindparams(mailboxes=mailboxes, storage_mb=storage_mb, key=key)
        )


def downgrade() -> None:
    with op.batch_alter_table("plans") as batch:
        for column in COLUMNS:
            batch.drop_column(column)
