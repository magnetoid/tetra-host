"""Connections of AI apps that signed in: their codes, their tokens, and when they end."""

import asyncio
import hashlib
from base64 import urlsafe_b64encode
from datetime import UTC, datetime, timedelta

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from plugin_people import seed_people, set_plugin
from sqlalchemy import func, select, update
from test_backup_models import Migrations

from alembic import command
from app.db import session_scope
from app.models import AdminUser, AiAppCode, AiAppToken, ApiToken, PluginSwitch, Tenant
from app.models.api_token import KIND_MCP
from app.modules.auth.service import AuthService
from app.modules.mcp import connections
from app.modules.mcp.connections import Connections, InvalidGrant, Paused, end_after_use, tidy
from app.modules.mcp.service import allowed
from app.services.api_tokens import ApiTokenService, hash_token

APP = "https://claude.ai/oauth/app.json"
BACK = "https://claude.ai/api/mcp/auth_callback"
VERIFIER = "v" * 43
CHALLENGE = urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()


@pytest.fixture
def people(client):
    return seed_people(client)


@pytest.fixture
def clock(monkeypatch):
    """Moves the time of connections. The rest of the panel doesn't notice."""
    ahead = [timedelta()]
    monkeypatch.setattr(connections, "utc_now", lambda: datetime.now(UTC) + ahead[0])
    monkeypatch.setattr("app.services.api_tokens.utc_now", lambda: datetime.now(UTC) + ahead[0])

    def move(**by):
        ahead[0] += timedelta(**by)

    return move


async def _in_session(work):
    async with session_scope() as session:
        return await work(session)


def db(work):
    return asyncio.run(_in_session(work))


def change(model, where, **values):
    db(lambda s: s.execute(update(model).where(where).values(**values)))


async def person(session, email="owner@acme.example") -> AdminUser:
    return await session.scalar(select(AdminUser).where(AdminUser.email == email))


def start(name="Claude", scope="full", email="owner@acme.example") -> str:
    async def work(session):
        return await Connections(session).start(
            await person(session, email), client_id=APP, name=name, scope=scope,
            redirect_uri=BACK, challenge=CHALLENGE,
        )

    return db(work)


def redeem(code, client_id=APP, redirect_uri=BACK, verifier=VERIFIER):
    return db(lambda s: Connections(s).redeem(
        code, client_id=client_id, redirect_uri=redirect_uri, verifier=verifier
    ))


def refresh(token, client_id=APP):
    return db(lambda s: Connections(s).refresh(token, client_id=client_id))


def by_access(token):
    return db(lambda s: Connections(s).by_access(token))


def connection() -> ApiToken:
    return db(lambda s: s.scalar(select(ApiToken).where(ApiToken.kind == KIND_MCP)))


def refused(work, *args, **kwargs):
    # Outside the session's block on purpose: what is refused is rolled back there.
    with pytest.raises(InvalidGrant):
        work(*args, **kwargs)


# ── Codes ──────────────────────────────────────────────────────────────────


def test_a_code_gives_a_pair_once(client, people):
    code = start()
    tokens = redeem(code)
    assert code.startswith("tetra_code_")
    assert tokens.access.startswith("tetra_access_") and tokens.refresh.startswith("tetra_refresh_")
    assert (tokens.expires_in, tokens.scope) == (3600, "tetra:read tetra:write")
    found = by_access(tokens.access)
    assert (found.name, found.client_id, found.scope, found.prefix) == ("Claude", APP, "full", "")
    assert by_access(tokens.refresh) is None and by_access(code) is None
    refused(redeem, code)
    assert connection().revoked
    assert by_access(tokens.access) is None
    refused(refresh, tokens.refresh)


def test_only_hashes_are_kept(client, people):
    code = start()
    tokens = redeem(code)
    kept = db(lambda s: s.scalars(select(AiAppToken.token_hash))).all()
    assert sorted(kept) == sorted([hash_token(tokens.access), hash_token(tokens.refresh)])
    assert db(lambda s: s.scalar(select(AiAppCode.code_hash))) == hash_token(code)


@pytest.mark.parametrize("wrong", [
    {"client_id": "https://evil.example/app.json"}, {"client_id": ""}, {"redirect_uri": BACK + "/"},
    {"redirect_uri": ""}, {"verifier": "w" * 43}, {"verifier": ""}, {"verifier": CHALLENGE}, {"verifier": "ä" * 43},
])
def test_a_code_needs_the_same_app_address_and_proof(client, people, wrong):
    code = start()
    refused(redeem, code, **wrong)
    assert redeem(code)


def test_a_code_without_redirect_uri_works(client, people):
    assert redeem(start(), redirect_uri=None)


def test_a_code_lasts_a_minute(client, people, clock):
    code = start()
    clock(seconds=61)
    refused(redeem, code)


def test_a_code_nobody_fetched_leaves_no_connection(client, people, clock):
    start()
    assert db(lambda s: _free(s)) == "Claude 2"
    clock(seconds=61)
    assert db(lambda s: _free(s)) == "Claude"
    db(lambda s: tidy(connections.utc_now()))
    row = connection()
    assert row is not None and row.revoked


async def _free(session, wanted="Claude"):
    return await Connections(session).free_name(await person(session), wanted)


def test_names_are_told_apart(client, people):
    redeem(start("Claude"))
    redeem(start("claude 2"))
    assert db(lambda s: _free(s)) == "Claude 3"
    assert db(lambda s: _free(s, "ChatGPT")) == "ChatGPT"
    redeem(start("x" * 60))
    assert db(lambda s: _free(s, "x" * 60)) == "x" * 58 + " 2"


# ── Refreshing ─────────────────────────────────────────────────────────────


def test_refresh_gives_a_new_pair(client, people, clock):
    first = redeem(start())
    second = refresh(first.refresh)
    assert len({first.access, first.refresh, second.access, second.refresh}) == 4
    assert by_access(first.access) and by_access(second.access)
    clock(minutes=59)
    assert by_access(first.access)
    clock(minutes=2)
    assert by_access(first.access) is None and by_access(second.access) is None
    assert refresh(second.refresh)


def test_a_refresh_token_belongs_to_its_app(client, people):
    tokens = redeem(start())
    refused(refresh, tokens.refresh, client_id="https://evil.example/app.json")
    refused(refresh, tokens.access)
    refused(refresh, "tetra_refresh_nonsense")
    assert refresh(tokens.refresh)


def test_a_lost_answer_can_be_asked_for_again(client, people):
    old = redeem(start())
    first = refresh(old.refresh)
    second = refresh(old.refresh)
    assert by_access(first.access) is None
    refused(refresh, first.refresh)
    assert by_access(second.access) and refresh(second.refresh)


@pytest.mark.parametrize("theft", ["late", "access used", "refresh used"])
def test_a_stolen_refresh_token_ends_the_connection(client, people, clock, theft):
    old = redeem(start())
    pair = refresh(old.refresh)
    if theft == "late":
        clock(seconds=61)
    elif theft == "access used":
        assert by_access(pair.access)
    else:
        pair = refresh(pair.refresh)
    refused(refresh, old.refresh)
    assert connection().revoked
    assert by_access(pair.access) is None
    refused(refresh, pair.refresh)


@pytest.mark.parametrize("many", [2, 5])
def test_two_refreshes_at_once_leave_one_pair(client, people, many):
    old = redeem(start())

    async def ask():
        async with session_scope() as session:
            return await Connections(session).refresh(old.refresh, client_id=APP)

    async def all_at_once():
        return await asyncio.gather(*(ask() for _ in range(many)))

    pairs = asyncio.run(all_at_once())
    assert len(pairs) == many
    assert sum(by_access(pair.access) is not None for pair in pairs) == 1
    assert not connection().revoked


# ── The end ────────────────────────────────────────────────────────────────


def _days_left(row) -> float:
    return (row.expires_at.replace(tzinfo=UTC) - connections.utc_now()) / timedelta(days=1)


def test_use_moves_the_end(client, people, clock):
    tokens = redeem(start())
    assert _days_left(connection()) == pytest.approx(90, abs=0.01)
    for _ in range(4):
        clock(days=80)
        tokens = refresh(tokens.refresh)
        by_access(tokens.access)
    assert _days_left(connection()) == pytest.approx(365 - 320, abs=0.01)
    clock(days=46)
    refused(refresh, tokens.refresh)


def test_the_rule_for_the_end():
    made = datetime(2026, 1, 1, tzinfo=UTC)
    row = ApiToken(created_at=made.replace(tzinfo=None))
    assert end_after_use(row, made + timedelta(days=10)) == made + timedelta(days=100)
    assert end_after_use(row, made + timedelta(days=300)) == made + timedelta(days=365)


def test_a_key_made_by_hand_keeps_its_end(client, people):
    async def make(session):
        made = await ApiTokenService(session, KIND_MCP).create(
            admin=await person(session), name="Key", scope="read", expires_in_days=5
        )
        return made.secret, made.row.expires_at

    secret, end = db(make)
    row = db(lambda s: ApiTokenService(s, KIND_MCP).authenticate(secret))
    assert row.last_used_at is not None and row.expires_at.replace(tzinfo=UTC) == end


@pytest.mark.parametrize("pause", ["everybody", "team", "stopped"])
def test_paused_keeps_the_refresh_token(client, people, pause):
    tokens = redeem(start())
    code = start("Second")
    team = db(lambda s: s.scalar(select(Tenant.id).where(Tenant.slug == "acme")))
    if pause == "stopped":
        change(Tenant, Tenant.id == team, status="suspended")
    else:
        switch = {"tenant_id": team if pause == "team" else "", "plugin_key": "mcp", "enabled": False}
        db(lambda s: _add(s, PluginSwitch(**switch)))
    with pytest.raises(Paused):
        refresh(tokens.refresh)
    with pytest.raises(Paused):
        redeem(code)
    change(Tenant, Tenant.id == team, status="active")
    change(PluginSwitch, PluginSwitch.plugin_key == "mcp", enabled=True)
    assert refresh(tokens.refresh) and redeem(code)


async def _add(session, row):
    session.add(row)


@pytest.mark.parametrize("end", ["disconnected", "switched off", "moved", "cut off", "by the app"])
def test_ended_with_the_person(client, people, end):
    tokens = redeem(start())
    me = AdminUser.email == "owner@acme.example"

    async def other(session):
        return await session.scalar(select(Tenant.id).where(Tenant.slug == "other"))

    async def cut_off(session):
        await ApiTokenService(session, KIND_MCP).revoke_all(await person(session))

    if end == "disconnected":
        found = connection().id
        db(lambda s: _revoke(s, found))
    elif end == "switched off":
        change(AdminUser, me, is_active=False)
    elif end == "moved":
        change(AdminUser, me, tenant_id=db(other))
    elif end == "cut off":
        db(cut_off)
    else:
        db(lambda s: Connections(s).end(tokens.access, client_id="https://evil.example/app.json"))
        assert by_access(tokens.access)
        db(lambda s: Connections(s).end(tokens.refresh, client_id=APP))
    assert by_access(tokens.access) is None
    refused(refresh, tokens.refresh)


async def _revoke(session, key_id):
    assert await ApiTokenService(session, KIND_MCP).revoke(await person(session), key_id)


def test_a_new_password_ends_no_connection(client, people):
    tokens = redeem(start())
    change(
        AdminUser, AdminUser.email == "owner@acme.example",
        password_hash=db(lambda s: _hash(s, "another-long-password")),
    )
    assert by_access(tokens.access) and refresh(tokens.refresh)


async def _hash(session, password):
    return AuthService(session).hash_password(password)


def test_tidy(client, people, clock):
    kept = refresh(redeem(start("Kept")).refresh)
    redeem(start("Ended"))
    change(ApiToken, ApiToken.name == "Ended", revoked=True)
    ended = db(lambda s: s.scalar(select(ApiToken.id).where(ApiToken.name == "Ended")))
    clock(hours=2)
    db(lambda s: tidy(connections.utc_now()))
    rows = db(lambda s: s.scalars(select(AiAppToken))).all()
    assert {row.kind for row in rows} == {"refresh"} and ended not in {row.connection_id for row in rows}
    assert db(lambda s: s.scalar(select(func.count()).select_from(AiAppCode))) == 1
    clock(hours=23)
    db(lambda s: tidy(connections.utc_now()))
    assert db(lambda s: s.scalar(select(func.count()).select_from(AiAppCode))) == 0
    assert db(lambda s: s.scalar(select(func.count()).select_from(ApiToken))) == 2
    assert refresh(kept.refresh)


def test_tidy_leaves_no_tokens_of_a_connection_that_ran_out(client, people, clock):
    tokens = refresh(redeem(start("Unused")).refresh)
    clock(days=91)
    for _ in range(2):  # the second round must not take it for one that nobody fetched
        db(lambda s: tidy(connections.utc_now()))
        assert db(lambda s: s.scalar(select(func.count()).select_from(AiAppToken))) == 0
        assert connection().revoked is False
    refused(refresh, tokens.refresh)


# ── What it may do ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(("scope", "setting", "may"), [
    ("full", "yes", "full"), ("full", "no", "read"), ("read", "yes", "read"), ("ask", "yes", "read"), ("", "yes", "read"),
])
def test_the_stricter_one_holds(client, people, scope, setting, may):
    set_plugin("acme", "mcp", changes=setting)
    tokens = redeem(start())
    change(ApiToken, ApiToken.kind == KIND_MCP, scope=scope)

    async def work(session):
        return await allowed(session, scope, (await person(session)).tenant_id)

    assert db(work) == may
    told = "tetra:read tetra:write" if may == "full" else "tetra:read"
    assert refresh(tokens.refresh).scope == told


def test_an_unknown_scope_opens_nothing(client, people):
    async def make(session):
        return await ApiTokenService(session).create(admin=await person(session), name="x", scope="ask")

    with pytest.raises(ValueError):
        db(make)
    made = client.post("/api/v1/account/tokens", headers=people.owner, json={"name": "ci"}).json()
    change(ApiToken, ApiToken.name == "ci", scope="ask")
    as_key = {"Authorization": f"Bearer {made['token']}"}
    assert client.get("/api/v1/auth/me", headers=as_key).status_code == 200
    assert client.post("/api/v1/account/tokens", headers=as_key, json={"name": "b"}).status_code == 403


# ── The migration ──────────────────────────────────────────────────────────

SIGN_IN = {"ai_app_codes", "ai_app_tokens"}


def test_the_migration_goes_up_down_and_up_again(tmp_path):
    database = Migrations(tmp_path / "before.db", without=SIGN_IN)
    with database.engine.begin() as connection:
        # Not DROP COLUMN, which the SQLite of enterprise Linux 8 doesn't know.
        with Operations(MigrationContext.configure(connection)).batch_alter_table("api_tokens") as batch:
            batch.drop_column("client_id")
        connection.exec_driver_sql(
            "INSERT INTO api_tokens (id, tenant_id, admin_user_id, name, prefix, token_hash, created_at, revoked)"
            " VALUES ('k', 't', 'a', 'old', 'p', 'h', '2026-01-01', 0)"
        )
    database.move(command.stamp, "0030_panel_email")
    assert SIGN_IN <= set(database.move(command.upgrade, "0028_ai_app_sign_in"))
    with database.engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT client_id FROM api_tokens").scalar_one() == ""
    assert not SIGN_IN & set(database.move(command.downgrade, "0030_panel_email"))
    assert SIGN_IN <= set(database.move(command.upgrade, "head"))
    database.assert_as_the_models_say(SIGN_IN | {"api_tokens"})


def test_the_migration_accepts_tables_that_the_panel_made_when_it_started(tmp_path):
    database = Migrations(tmp_path / "before.db", without=set())
    database.move(command.stamp, "0030_panel_email")
    database.move(command.upgrade, "head")
    database.assert_as_the_models_say(SIGN_IN | {"api_tokens"})
