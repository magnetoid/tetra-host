"""The rows that every start makes sure of. The same statements run on SQLite and on PostgreSQL."""

import re
from datetime import datetime

import pytest
from sqlalchemy import TextClause, create_engine, event, select
from sqlalchemy.dialects import postgresql

import app.models  # noqa: F401
from app.db import first_rows
from app.db.base import Base
from app.models import AdminUser, Plan, Tenant


@pytest.fixture
def database(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'first.db'}")
    with engine.begin() as connection:
        Base.metadata.create_all(connection)
        yield connection
    engine.dispose()


def test_no_statement_puts_a_number_into_a_yes_no_column(database):
    """PostgreSQL refuses it. SQLite can't tell."""
    said = []
    event.listen(database, "before_execute", lambda _c, statement, *_: said.append(statement))
    first_rows.make_sure(database)
    assert said
    assert not [s for s in said if isinstance(s, TextClause)]
    words = [str(s.compile(dialect=postgresql.dialect())) for s in said]
    yes_no = r"is_(platform_scope|archived|active)\s*(=|IS|IS NOT)\s*[01]\b"
    assert not [w for w in words if re.search(yes_no, w)]


def test_the_plans_are_there_once(database):
    first_rows.make_sure(database)
    first_rows.make_sure(database)
    plans = database.execute(select(Plan.key, Plan.is_archived, Plan.created_at).order_by(Plan.sort_order)).all()
    assert [(p.key, p.is_archived) for p in plans] == [("free", False), ("pro", False), ("business", False)]
    assert all(isinstance(p.created_at, datetime) for p in plans)


def test_a_start_with_nothing_to_do_changes_no_time(database):
    """`updated_at` says when somebody changed a team, not when the panel started."""
    then = datetime(2026, 1, 2)
    first_rows.make_sure(database)
    database.execute(Tenant.__table__.insert().values(
        id="t1", name="Us", slug="us", status="active", is_platform_scope=False, updated_at=then,
    ))
    database.execute(AdminUser.__table__.insert().values(
        id="a1", tenant_id="t1", email="us@example.test", full_name="Us", password_hash="x",
        role="platform_admin", updated_at=then,
    ))
    first_rows.make_sure(database)
    team = database.execute(select(Tenant.is_platform_scope, Tenant.plan_id, Tenant.updated_at)).one()
    assert team.is_platform_scope is True and team.plan_id
    assert team.updated_at.replace(tzinfo=None) == then
