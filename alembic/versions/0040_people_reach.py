"""What a person can reach: everything, or the projects they were given.

Revision ID: 0040_people_reach
Revises: 0035_popular_repos
"""

import sqlalchemy as sa

from alembic import op

revision = "0040_people_reach"
down_revision = "0035_popular_repos"
branch_labels = None
depends_on = None

COLUMNS = {
    "admin_users": lambda: [
        sa.Column("reach", sa.String(10), nullable=False, server_default="all"),
        sa.Column("looks_after_mail", sa.Boolean(), nullable=False, server_default=sa.false()),
    ],
    "tenant_invites": lambda: [sa.Column("reach", sa.Text(), nullable=False, server_default="")],
    "deploy_hooks": lambda: [sa.Column("created_by", sa.String(36), nullable=True)],
    "notification_channels": lambda: [sa.Column("created_by", sa.String(36), nullable=True)],
    # Who uses single sign-on today goes on as it was. Those who set it up from now on choose.
    "tenant_sso_configs": lambda: [
        sa.Column("new_people_reach", sa.String(10), nullable=False, server_default="all"),
    ],
}


def _columns(table: str) -> set[str]:
    there = sa.inspect(op.get_bind())
    return {c["name"] for c in there.get_columns(table)} if there.has_table(table) else set()


def upgrade() -> None:
    # A new database gets its tables from the models before it is stamped.
    for table, columns in COLUMNS.items():
        there = _columns(table)
        for column in columns():
            if there and column.name not in there:
                op.add_column(table, column)
    if "project_access" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "project_access",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("person_id", sa.String(36), sa.ForeignKey("admin_users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project", sa.String(20), nullable=False),
        sa.Column("mail", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("person_id", "project_id", name="uq_project_access_person_project"),
    )
    op.create_index("ix_project_access_tenant_id", "project_access", ["tenant_id"])
    op.create_index("ix_project_access_project_id", "project_access", ["project_id"])


def downgrade() -> None:
    op.drop_table("project_access")
    for table, columns in COLUMNS.items():
        there = _columns(table)
        gone = [column.name for column in columns() if column.name in there]
        if gone:
            with op.batch_alter_table(table) as batch:
                for name in gone:
                    batch.drop_column(name)
