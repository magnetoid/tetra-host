"""One deploy key per team and repository: made here, pasted at the Git host, never shown whole."""

import asyncio

import pytest
import sqlalchemy as sa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_ssh_private_key
from sqlalchemy import func, select

from app.db import session_scope
from app.models import DeployKey
from app.services import secrets
from app.services.builder import HOST_CHANGED, NO_ACCESS, NO_ANSWER, NOT_PUBLIC, Read
from app.services.deploy_keys import DeployKeys, KeyProblem
from app.services.git_host_keys import HOST_KEYS
from app.services.git_ssh import fingerprint

SHOP = "https://github.com/acme/shop"
OWN = "git@git.example.com:acme/shop.git"
ONE, TWO = "ssh-ed25519 " + "A" * 43 + "=", "ssh-ed25519 " + "B" * 43 + "="
TEAM, OTHER = "team-a", "team-b"


class Host:
    """The Git hosts. ``knows`` holds the public halves that were pasted there."""

    def __init__(self):
        self.knows, self.identity, self.open, self.away, self.asked = set(), ONE, False, "", []

    async def readable(self, git_url, *, access=None, panel_access=False):
        self.asked.append((git_url, access, panel_access))
        if self.away:
            return Read(False, self.away)
        if access is None:
            return Read(self.open, "" if self.open else NO_ACCESS)
        own = access.repository.host not in HOST_KEYS
        if own and access.host_key and access.host_key != self.identity:
            return Read(False, HOST_CHANGED, access.host_key)
        shown = self.identity if own else access.host_key
        if not access.private_key:
            return Read(False, NO_ACCESS, shown)
        public = load_ssh_private_key(access.private_key.encode(), None).public_key().public_bytes_raw()
        ok = any(public in _raw(line) for line in self.knows)
        return Read(ok, "" if ok else NO_ACCESS, shown)


def _raw(line: str) -> bytes:
    from base64 import b64decode

    return b64decode(line.split()[1])


@pytest.fixture
def git(client):
    return Host()


def do(git, work):
    async def run():
        async with session_scope() as session:
            return await work(DeployKeys(session, git))

    return asyncio.run(run())


def rows() -> list[DeployKey]:
    async def read():
        async with session_scope() as session:
            return list(await session.scalars(select(DeployKey).order_by(DeployKey.made_at)))

    return asyncio.run(read())


def make(git, address=SHOP, team=TEAM):
    return do(git, lambda keys: keys.make(team, address))


def check(git, address=SHOP, team=TEAM, **more):
    return do(git, lambda keys: keys.check(team, address, **more))


def get(git, address=SHOP, team=TEAM):
    return do(git, lambda keys: keys.get(team, address))


def access(git, address=SHOP, team=TEAM):
    return do(git, lambda keys: keys.access(team, address))


def refused(work, code, words=""):
    with pytest.raises(KeyProblem) as problem:
        work()
    assert problem.value.status_code == code and words in problem.value.message


def pasted(git, address=SHOP, team=TEAM):
    """A key that is in use."""
    git.knows.add(make(git, address, team).waiting.public_key)
    assert check(git, address, team).readable
    return get(git, address, team).in_use


def test_a_key_is_made_and_its_private_half_is_encrypted(git):
    view = make(git)
    assert view.in_use is None and view.waiting.public_key.startswith("ssh-ed25519 ")
    assert view.waiting.public_key.endswith(" tetra github.com/acme/shop")
    assert (view.repository, view.address) == ("github.com/acme/shop", "git@github.com:acme/shop.git")
    assert view.add_url == "https://github.com/acme/shop/settings/keys/new"
    (row,) = rows()
    assert "PRIVATE" not in row.private_key
    private = load_ssh_private_key(secrets.decrypt(row.private_key).encode(), None)
    assert isinstance(private, Ed25519PrivateKey)
    assert view.waiting.fingerprint == fingerprint(row.public_key)
    assert "PRIVATE" not in repr(view) and row.private_key not in repr(view)


def test_every_form_of_the_address_finds_it(git):
    made = make(git).waiting
    assert get(git, "git@github.com:Acme/Shop.git").waiting == made


def test_the_first_check_puts_it_in_use(git):
    waiting = make(git).waiting
    first = check(git)
    assert (first.readable, first.reason, first.message) == (
        False, NO_ACCESS, "This repository doesn't know the panel's key.",
    )
    assert access(git) is None
    git.knows.add(waiting.public_key)
    second = check(git)
    assert (second.readable, second.message) == (True, "The panel can read it.")
    assert second.key.waiting is None and second.key.in_use.public_key == waiting.public_key
    assert second.key.in_use.checked_at is not None
    assert access(git).repository.key == "github.com/acme/shop"


def test_a_new_key_waits_until_a_check_passes_with_it(git):
    old = pasted(git)
    new = make(git).waiting
    assert get(git).in_use == old and new.public_key != old.public_key
    # The old one still works, so the repository can be read, and the new one goes on waiting.
    still = check(git)
    assert still.readable and still.key.waiting.public_key == new.public_key
    assert still.key.in_use.public_key == old.public_key
    # And says so: whoever thinks that the new one passed removes the old one at the Git host.
    assert still.reason == "old_key"
    assert still.message == "The panel can read it with the old key. The Git host doesn't know the new one yet."
    git.knows = {new.public_key}
    after = check(git).key
    assert (after.in_use.public_key, after.waiting) == (new.public_key, None)
    assert len(rows()) == 1


def test_a_second_new_key_takes_the_place_of_the_first(git):
    first, second = make(git).waiting, make(git).waiting
    assert first.public_key != second.public_key and len(rows()) == 1


def test_a_public_repository_needs_no_key(git):
    git.open = True
    assert check(git).readable
    assert git.asked == [(SHOP, None, False)]
    assert check(git, "https://git.example.com/a/b", panel_access=True).readable
    assert git.asked[-1] == ("https://git.example.com/a/b", None, True)


def test_a_key_the_host_forgot_isnt_in_the_way_of_a_repository_that_became_public(git):
    pasted(git)
    git.knows, git.open = set(), True
    assert check(git).readable and access(git) is None


def test_a_repository_that_anybody_can_read_says_nothing_good_about_a_new_key(git):
    """Somebody makes a key before the repository becomes private, and must know whether it was pasted right."""
    git.open = True
    make(git)
    found = check(git)
    assert (found.readable, found.reason, bool(found.key.waiting)) == (True, "public", True)
    assert found.message == "The panel can read it, as anybody can. The Git host doesn't know the new key yet."


def test_without_a_key_nobody_is_told_about_one(git):
    assert check(git).message == "The panel can't read this repository. Check the address. A private one needs a deploy key."
    make(git)
    assert check(git).message == "This repository doesn't know the panel's key."


def test_the_web_address_of_another_host_asks_for_the_ssh_one(git):
    refused(lambda: make(git, "https://git.example.com/acme/shop"), 422,
            "For this Git host, enter the SSH address of the repository, such as git@git.example.com:acme/shop.git.")
    view = get(git, "https://git.example.com/acme/shop")
    assert (view.repository, view.address, view.in_use, view.waiting) == ("", "", None, None)
    assert access(git, "https://git.example.com/acme/shop") is None


def test_the_identity_of_another_host_is_kept_at_the_first_check(git):
    waiting = make(git, OWN).waiting
    assert get(git, OWN).host_fingerprint == ""
    assert not check(git, OWN).readable
    assert get(git, OWN).host_fingerprint == fingerprint(ONE)
    git.knows.add(waiting.public_key)
    assert check(git, OWN).readable and access(git, OWN).host_key == ONE


def test_a_changed_host_is_accepted_only_by_its_fingerprint(git):
    pasted(git, OWN)
    git.identity = TWO
    changed = check(git, OWN)
    assert (changed.readable, changed.reason) == (False, HOST_CHANGED)
    assert changed.message.startswith("The Git host isn't the one it was.")
    assert (changed.key.host_fingerprint, changed.key.offered_host_fingerprint) == (fingerprint(ONE), fingerprint(TWO))
    # Who the new host is was asked without offering it a key.
    assert git.asked[-1][1].private_key == ""
    assert access(git, OWN).host_key == ONE
    refused(lambda: do(git, lambda keys: keys.accept_host(TEAM, OWN, fingerprint(ONE))), 409)
    view = do(git, lambda keys: keys.accept_host(TEAM, OWN, fingerprint(TWO)))
    assert (view.host_fingerprint, view.offered_host_fingerprint) == (fingerprint(TWO), "")
    assert check(git, OWN).readable


def test_a_host_that_is_itself_again_has_nothing_to_accept(git):
    """Accepting what was seen for a moment would trust whoever stood in between."""
    pasted(git, OWN)
    git.identity = TWO
    assert check(git, OWN).key.offered_host_fingerprint
    git.identity = ONE
    assert check(git, OWN).key.offered_host_fingerprint == ""
    refused(lambda: do(git, lambda keys: keys.accept_host(TEAM, OWN, fingerprint(TWO))), 409)
    assert access(git, OWN).host_key == ONE


def test_the_teams_next_repository_there_expects_the_same_host(git):
    pasted(git, OWN)
    git.identity = TWO
    for address, reason in (
        ("git@git.example.com:acme/api.git", HOST_CHANGED), ("ssh://git@git.example.com:2222/acme/api", NO_ACCESS),
    ):
        make(git, address)
        assert check(git, address).reason == reason
    make(git, OWN, OTHER)
    assert check(git, OWN, OTHER).reason == NO_ACCESS


def test_a_key_made_before_the_first_check_expects_the_same_host_too(git):
    api = "git@git.example.com:acme/api.git"
    make(git, api)
    pasted(git, OWN)
    git.identity = TWO
    found = check(git, api)
    assert (found.reason, found.key.host_fingerprint) == (HOST_CHANGED, fingerprint(ONE))


def test_two_users_of_a_host_have_a_key_each(git):
    alice, bob = "ssh://alice@git.example.com/shop.git", "ssh://bob@git.example.com/shop.git"
    first = pasted(git, alice)
    second = pasted(git, bob)
    assert first.fingerprint != second.fingerprint
    assert get(git, alice).in_use.fingerprint == first.fingerprint
    assert access(git, alice).private_key != access(git, bob).private_key


def test_the_host_is_the_same_one_for_another_user(git):
    pasted(git, "ssh://alice@git.example.com/shop.git")
    make(git, "bob@git.example.com:shop.git")
    git.identity = TWO
    assert check(git, "bob@git.example.com:shop.git").reason == HOST_CHANGED
    # A name that only starts the same is another host.
    make(git, "bob@git.example.com.au:shop.git")
    assert check(git, "bob@git.example.com.au:shop.git").reason == NO_ACCESS


def test_the_identity_that_was_accepted_last_counts_for_the_next_repository(git):
    for address in ("git@git.example.com:acme/a.git", OWN, "git@git.example.com:acme/z.git"):
        pasted(git, address)
    git.identity = TWO
    check(git, OWN)
    do(git, lambda keys: keys.accept_host(TEAM, OWN, fingerprint(TWO)))
    assert check(git, OWN).readable
    make(git, "git@git.example.com:acme/new.git")
    assert check(git, "git@git.example.com:acme/new.git").reason == NO_ACCESS


def test_nothing_is_locked_while_the_host_is_asked_again(git):
    """The key that waits was refused, and the one in use is tried: others may write meanwhile."""
    pasted(git, OWN)
    make(git, OWN)
    written = []

    class Busy:
        async def readable(self, git_url, **more):
            async with session_scope() as session:
                await session.execute(sa.update(DeployKey).where(DeployKey.repository == "x").values(state="x"))
            written.append(git_url)
            return await git.readable(git_url, **more)

    assert do(Busy(), lambda keys: keys.check(TEAM, OWN)).reason == "old_key"
    assert len(written) == 2


def test_a_new_key_doesnt_accept_a_changed_host(git):
    pasted(git, OWN)
    git.identity = TWO
    git.knows.add(make(git, OWN).waiting.public_key)
    assert check(git, OWN).reason == HOST_CHANGED
    assert access(git, OWN).host_key == ONE


def test_nothing_to_accept(git):
    pasted(git, OWN)
    refused(lambda: do(git, lambda keys: keys.accept_host(TEAM, OWN, fingerprint(TWO))), 409)
    refused(lambda: do(git, lambda keys: keys.accept_host(TEAM, OWN, "")), 409)


@pytest.mark.parametrize("reason", [NO_ANSWER, NOT_PUBLIC])
def test_a_host_that_isnt_there_changes_nothing(git, reason):
    old = pasted(git)
    git.away = reason
    found = check(git)
    assert (found.readable, found.reason) == (False, reason) and found.message
    assert get(git).in_use.public_key == old.public_key and access(git)


def test_a_key_that_cant_be_decrypted_says_so(git, monkeypatch):
    pasted(git)
    monkeypatch.setattr(secrets, "decrypt", lambda token: "")
    refused(lambda: access(git), 409, "The key can't be read any more. Make a new one.")
    found = check(git)
    assert (found.readable, found.reason) == (False, "key_lost")
    assert found.message == "The key can't be read any more. Make a new one." and found.key.in_use
    git.open = True
    assert check(git).readable and access(git) is None


def test_a_new_key_helps_when_the_old_one_cant_be_decrypted(git, monkeypatch):
    pasted(git)
    old, real = rows()[0].private_key, secrets.decrypt
    monkeypatch.setattr(secrets, "decrypt", lambda token: "" if token == old else real(token))
    new = make(git).waiting
    # Not pasted yet. "Make a new one" would throw away the one that somebody is about to paste.
    assert (check(git).reason, check(git).message) == (NO_ACCESS, "This repository doesn't know the panel's key.")
    git.knows.add(new.public_key)
    assert check(git).readable and access(git)


def test_work_that_waits_for_a_slow_host_holds_no_connection(client):
    """The panel has 15 for everybody."""
    async def count(session):
        return await session.scalar(select(func.count()).select_from(DeployKey))

    async def run():
        asked, go = asyncio.Event(), asyncio.Event()

        class Slow:
            async def readable(self, git_url, **more):
                asked.set()
                await go.wait()
                return Read(False, NO_ANSWER)

        async def one(work):
            async with session_scope() as session:
                await count(session)  # as the check who is signed in does
                await work(DeployKeys(session, Slow()))

        waiting = [asyncio.create_task(one(work)) for _ in range(10) for work in (
            lambda keys: keys.check(TEAM, SHOP), lambda keys: keys.make(TEAM, SHOP))]
        try:
            await asked.wait()
            await asyncio.sleep(0.5)
            async with asyncio.timeout(5), session_scope() as session:
                await count(session)
        finally:
            go.set()
            await asyncio.gather(*waiting, return_exceptions=True)

    asyncio.run(run())


def test_a_new_key_made_right_after_a_check_leaves_the_one_that_passed(git):
    git.knows.add(make(git).waiting.public_key)

    async def run():
        async with session_scope() as first:
            assert (await DeployKeys(first, git).check(TEAM, SHOP)).readable
            async with session_scope() as second:  # before the first request has ended
                await DeployKeys(second, git).make(TEAM, SHOP)

    asyncio.run(run())
    key = get(git)
    assert key.in_use.public_key in git.knows and key.waiting.public_key not in git.knows


def test_another_team_sees_and_uses_nothing(git):
    mine = pasted(git, OWN)
    other = get(git, OWN, OTHER)
    assert (other.in_use, other.waiting, other.host_fingerprint) == (None, None, "")
    assert access(git, OWN, OTHER) is None
    assert check(git, OWN, OTHER).reason == NO_ACCESS
    git.identity = TWO
    check(git, OWN)
    refused(lambda: do(git, lambda keys: keys.accept_host(OTHER, OWN, fingerprint(TWO))), 409)
    do(git, lambda keys: keys.remove(OTHER, OWN))
    assert get(git, OWN).in_use.public_key == mine.public_key
    theirs = make(git, OWN, OTHER).waiting
    assert theirs.public_key != mine.public_key and len(rows()) == 2


def test_remove(git):
    pasted(git)
    make(git)
    do(git, lambda keys: keys.remove(TEAM, SHOP))
    assert rows() == [] and access(git) is None


def test_a_key_removed_during_a_check_doesnt_come_back(git):
    git.knows.add(make(git).waiting.public_key)
    answers = git.readable

    async def slow(*args, **more):
        read = await answers(*args, **more)
        async with session_scope() as session:
            await DeployKeys(session, git).remove(TEAM, SHOP)
        return read

    git.readable = slow
    assert check(git).key.in_use is None and rows() == []


def test_the_migration_goes_up_down_and_up_again(tmp_path):
    from alembic import command
    from tests.test_alembic import _alembic_config

    engine = sa.create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    config = _alembic_config()

    def run(step, revision):
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            step(config, revision)

    def columns():
        found = sa.inspect(engine)
        return {c["name"] for c in found.get_columns("deploy_keys")} if found.has_table("deploy_keys") else None

    DeployKey.__table__.create(engine)
    run(command.stamp, "0028_ai_app_sign_in")
    run(command.upgrade, "0031_deploy_keys")
    wanted = {column.name for column in DeployKey.__table__.columns}
    assert columns() == wanted
    run(command.downgrade, "0028_ai_app_sign_in")
    assert columns() is None
    run(command.upgrade, "0031_deploy_keys")
    assert columns() == wanted
