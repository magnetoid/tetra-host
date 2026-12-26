"""Bringing back a mailbox from a backup: into a new folder of it, and nothing else changes."""

import subprocess
from datetime import timedelta
from types import SimpleNamespace

import pytest
from backup_helpers import NIGHT, MailWorld, change, ready, run, work_all
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import MailboxRestore, TenantResource
from app.modules.backups import mail, service
from app.modules.backups.mailboxes import Mailboxes, import_script, names_script
from app.modules.backups.restore import BackupNotFound
from app.modules.backups.runner import GB
from app.modules.backups.stores import BackupsNotReady
from app.services.restic import ResticError

NOON = NIGHT.replace(day=20, hour=12)
ANA = "ana@shop.example"
MB = 1000**2


class Post(MailWorld):
    """Its Dovecot answers what the panel asks while it brings a mailbox back."""

    def __init__(self):
        super().__init__()
        self.path = "maildir:/var/vmail/shop.example/ana/Maildir:VOLATILEDIR=/x:INDEX=/y"
        self.folders = ["INBOX", "Sent"]
        self.staged, self.back = 217, 217
        self.fails = {}
        self.asked = []
        self.taken = []
        self.stores = []
        self.made = ""

    async def in_mailcow(self, service, script):
        if service != mail.DOVECOT:
            return await super().in_mailcow(service, script)
        if self.mail_problem:
            return 1, "", self.mail_problem
        for step, mark in (
            ("import", "import -u"), ("recalc", "quota recalc"), ("remove", "rm -rf"),
            ("names", "mailbox rename"), ("where", "user -f mail"), ("folders", "mailbox list"), ("status", "mailbox status"),
            ("make", "mkdir"), ("files", "grep -c"),
        ):
            if mark in script:
                break
        self.asked.append((step, script))
        if step in self.fails:
            return 1, "", self.fails[step]
        return 0, {
            "where": self.path, "folders": "\n".join(self.folders), "files": f"{self.staged}\n",
            "status": f"messages\n{self.back}\n",
        }.get(step, ""), ""

    async def take_out(self, repo, snapshot, folder, target):
        self.asked.append(("take out", folder))
        self.stores.append("here" if repo.folder else "away")
        self.taken.append((snapshot, folder, target))
        if "take out" in self.fails:
            raise ResticError(self.fails["take out"])

    def steps(self):
        return [step for step, _ in self.asked]

    def script(self, step):
        return next(script for said, script in self.asked if said == step)


@pytest.fixture
def world(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "backup_dir", str(tmp_path / "store"))
    monkeypatch.setattr(settings, "backup_work_dir", str(tmp_path / "work"))
    monkeypatch.setattr(settings, "engine_stacks_dir", str(tmp_path / "stacks"))
    (tmp_path / "stacks").mkdir()
    return Post()


async def owns(tenant, domain="shop.example"):
    async with session_scope() as session:
        session.add(TenantResource(
            tenant_id=tenant, provider="mailcow", resource_type="mail_domain", external_id=domain,
        ))


async def a_backup(world, tenant="acme"):
    """One backup of mail, made when the domain was this team's."""
    if world.made:
        return world.made
    await ready()
    async with session_scope() as session:
        from app.models import Tenant

        session.add(Tenant(id=tenant, name=tenant, slug=tenant))
    await owns(tenant)
    world.now = NOON
    made = await world.runner.enqueue_mail("scheduled")
    await work_all(world)
    await change(made.id, created_at=NOON)
    world.asked.clear()
    world.made = made.id
    return made.id


def restored(world, *, tenant="acme", address=ANA, room=None, everybody=False, before=None):
    async def work():
        backup = await a_backup(world)
        if before is not None:
            await before(world, backup)
        boxes = Mailboxes(world.runner)
        wanted = await boxes.accept(tenant, backup, address, room, everybody=everybody)
        await boxes.run(wanted.id)
        async with session_scope() as session:
            return await session.get(MailboxRestore, wanted.id)

    return run(work)


def test_the_order_of_the_work(world):
    done = restored(world)
    assert (done.status, done.messages, done.error) == ("ok", 217, "") and done.finished_at
    assert world.steps() == [
        "where", "folders", "make", "take out", "files", "import", "names", "recalc", "status", "remove",
    ]
    assert "install -d -o vmail -g vmail -m 700 /var/vmail/_restored" in world.script("make")


def test_only_the_new_folder_is_seen(world):
    done = restored(world)
    [(snapshot, folder, target)] = world.taken
    assert (snapshot, folder) == ("snap-2", "/source/vmail/shop.example/ana/Maildir")
    assert (target.source, target.folder, target.read_only) == (
        "post_vmail-vol-1", f"_restored/{done.id}", False,
    )


@pytest.mark.parametrize(
    ("there", "named"),
    [
        (["INBOX"], "Restored 20 Dec"),
        (["Restored 20 Dec/INBOX"], "Restored 20 Dec 2"),
        (["restored 20 dec", "Restored 20 Dec 2/Sent"], "Restored 20 Dec 3"),
        (["Restored 20 December"], "Restored 20 Dec"),
    ],
)
def test_the_folder_is_named_by_its_day(world, there, named):
    world.folders = there
    assert restored(world).folder == named
    assert f"'{named}' all" in world.script("import")


@pytest.mark.parametrize("address", ["o'neil+x@shop.example", "$(id)@shop.example"])
def test_an_address_never_runs_as_a_command(world, address):
    world.who = {address: (1, 10, 0)}
    assert restored(world, address=address).status == "ok"
    said = subprocess.run(
        ["sh", "-c", world.script("where").replace("doveadm user", "printf '<%s>' ")],
        capture_output=True, text=True, check=True,
    )
    assert f"<{address}>" in said.stdout


@pytest.mark.parametrize(
    "address", ["a b@shop.example", "a/../b@shop.example", "*@shop.example", "a?@shop.example", "-A@shop.example", "ana"]
)
def test_an_address_that_is_none_is_refused_before_docker_is_asked(world, address):
    world.who[address] = (1, 10, 0)
    with pytest.raises(BackupNotFound):
        restored(world, address=address)
    assert not world.asked


@pytest.mark.parametrize(
    "path",
    [
        "maildir:/var/vmail/../etc:INDEX=/x", "maildir:/etc/x", "mdbox:/var/vmail/a/b", "maildir:/var/vmail/",
        "maildir:/var/vmail/_garbage/x",
    ],
)
def test_a_folder_that_leads_elsewhere_is_refused(world, path):
    world.path = path
    done = restored(world)
    assert done.status == "error" and "where this mailbox keeps its mail" in done.error
    assert not world.taken


def test_a_mailbox_that_is_switched_off_says_so(world):
    world.path = ""
    done = restored(world)
    assert (done.status, done.error) == (
        "error", "This mailbox is switched off, or isn't there any more. Switch it on first.",
    )


def test_another_teams_backup_is_not_there(world):
    async def now_mine(world, backup):
        async with session_scope() as session:
            for row in await session.scalars(select(TenantResource)):
                row.tenant_id = "later"

    for before in (None, now_mine):
        with pytest.raises(BackupNotFound):
            restored(world, tenant="later", before=before)
    assert not world.asked
    assert restored(world, tenant="platform", everybody=True).status == "ok"


def test_a_mailbox_that_was_not_in_it(world):
    with pytest.raises(BackupsNotReady) as refused:
        restored(world, address="new@shop.example", everybody=True)
    assert str(refused.value) == "This mailbox isn't in that backup."


def test_a_team_does_not_learn_who_else_was_in_it(world):
    with pytest.raises(BackupNotFound):
        restored(world, address="bob@other.example")
    with pytest.raises(BackupNotFound):
        restored(world, address="nobody@other.example")


def test_no_room_in_the_mailbox(world):
    world.who = {ANA: (10, 2 * GB, 5 * GB)}
    with pytest.raises(BackupsNotReady) as refused:
        restored(world, room=800 * MB)
    assert str(refused.value) == (
        "There isn't enough room in this mailbox: 1.2 GB more is needed. Make it larger first."
    )
    assert not world.asked


def test_room_is_looked_at_again_when_its_turn_comes(world):
    """It may have waited for hours, and nothing else would stop it."""
    async def filled(world, backup):
        world.who = {ANA: (300, 98_000, 100_000)}

    done = restored(world, room=50_000, before=filled)
    assert done.status == "error" and "1 MB more is needed" in done.error
    assert not world.taken


def test_no_room_on_the_server(world):
    async def full(world, backup):
        world.free = 5 * GB

    done = restored(world, before=full)
    assert done.status == "error" and "isn't enough space on the server" in done.error
    assert not world.taken


def test_one_at_a_time_for_a_mailbox(world):
    async def work():
        backup = await a_backup(world)
        boxes = Mailboxes(world.runner)
        first = await boxes.accept("acme", backup, ANA, None, everybody=False)
        with pytest.raises(BackupsNotReady, match="already"):
            await boxes.accept("acme", backup, ANA, None, everybody=False)
        await boxes.run(first.id)
        return await boxes.accept("acme", backup, ANA, None, everybody=False)

    assert run(work).status == "waiting"


def test_a_failed_import_says_what_is_there(world):
    world.fails["import"] = "Panic: /var/vmail/secret"
    world.back = 100
    done = restored(world)
    assert (done.status, done.messages) == ("error", 100)
    assert done.error == "It stopped halfway. What came back so far is in “Restored 20 Dec”."
    assert world.steps()[-4:] == ["names", "recalc", "status", "remove"]
    assert not any("expunge" in script or "delete" in script for _, script in world.asked)


def test_an_import_that_lost_some_says_so(world):
    world.back = 210
    done = restored(world)
    assert (done.status, done.messages) == ("error", 210)
    assert done.error == "Only 210 of 217 messages came back. They are in “Restored 20 Dec”."


def test_a_failure_before_the_import_changed_nothing(world):
    world.fails["take out"] = "cannot access /var/lib/docker/volumes/x"
    done = restored(world)
    assert done.status == "error" and "/var/lib" not in done.error
    assert done.error.startswith("Nothing was changed.")
    assert world.steps()[-1] == "remove" and "import" not in world.steps()


def test_a_mailbox_that_had_no_mail(world):
    world.fails["take out"] = "path source/vmail/shop.example/ana/Maildir: not found"
    done = restored(world)
    assert (done.status, done.error) == ("error", "There was no mail in this mailbox then.")
    world.fails.clear()
    world.staged = 0
    assert restored(world).error == "There was no mail in this mailbox then."


def test_what_cannot_be_removed_does_not_spoil_what_came_back(world):
    world.fails["remove"] = "busy"
    assert restored(world).status == "ok"


def test_the_folder_is_only_removed_when_no_import_runs():
    script = mail.remove_script("0a1b2c3d-0000-4000-8000-000000000000")
    assert script.index("kill $pids") < script.index("rm -rf")
    assert "rm -rf /var/vmail/_restored/0a1b2c3d-0000-4000-8000-000000000000" in script
    assert mail.remove_script("").rstrip().endswith("rm -rf /var/vmail/_restored")
    with pytest.raises(ValueError):
        mail.remove_script("../x")


def test_the_import_answers_how_it_ended_and_not_each_message(tmp_path):
    doveadm = tmp_path / "doveadm"
    doveadm.write_text(
        '#!/bin/sh\necho "$@" > "$0.asked"\n'
        "echo 'doveadm(ana): Info: copy from INBOX: uid=1' >&2\necho 'Panic: it broke' >&2\nexit 134\n"
    )
    doveadm.chmod(0o755)
    script = import_script(ANA, "/var/vmail/_restored/x", "Restored 20 Dec")
    done = subprocess.run(
        ["sh", "-c", script], capture_output=True, text=True, check=False,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin"},
    )
    assert done.returncode == 134
    assert done.stderr == "Panic: it broke\n"
    assert (tmp_path / "doveadm.asked").read_text().split() == [
        "-o", "plugin/acl=", "-o", "plugin/quota=", "import", "-u", ANA, "-s",
        "maildir:/var/vmail/_restored/x:INDEX=MEMORY:BROKENCHAR=^", "Restored", "20", "Dec", "all",
    ]


def test_folders_with_a_dot_get_their_name_back(tmp_path):
    asked = tmp_path / "asked"
    doveadm = tmp_path / "doveadm"
    doveadm.write_text(f"""#!/bin/sh
if [ "$2" = list ]; then
  printf '%s\\n' 'R/INBOX' 'R/a^2eb/c^2ed e' 'R/a^2eb' 'R/a^2eb/plain' "R/o'x^2ecom"; exit
fi
echo "$6 > $7" >> {asked}
# The parent went first, and took what is in it along.
case "$6" in 'R/a^2eb/'*) exit 68;; esac
""")
    doveadm.chmod(0o755)
    subprocess.run(
        ["sh", "-c", names_script(ANA, "R")], check=True, env={"PATH": f"{tmp_path}:/usr/bin:/bin"},
    )
    assert asked.read_text().splitlines() == [
        "R/a^2eb > R/a.b", "R/a^2eb/c^2ed e > R/a.b/c.d e", "R/a.b/c^2ed e > R/a.b/c.d e",
        "R/a^2eb/plain > R/a.b/plain",
        "R/o'x^2ecom > R/o'x.com",
    ]


def test_after_a_restart(world):
    async def work():
        backup = await a_backup(world)
        async with session_scope() as session:
            rows = [
                MailboxRestore(
                    backup_id=backup, tenant_id="acme", address=address, folder="Restored 20 Dec",
                    status=status,
                )
                for address, status in ((ANA, "running"), ("bob@shop.example", "waiting"))
            ]
            session.add_all(rows)
        boxes = Mailboxes(world.runner)
        started = []
        boxes.begin = started.append
        await boxes.recover()
        async with session_scope() as session:
            cut_off = await session.get(MailboxRestore, rows[0].id)
        return cut_off, started == [rows[1].id]

    cut_off, waits = run(work)
    assert cut_off.status == "error" and waits
    assert cut_off.error == "The panel restarted. What came back so far is in “Restored 20 Dec”."
    assert world.steps() == ["remove", "recalc"]


def test_after_a_restart_with_mailcow_down(world):
    async def work():
        backup = await a_backup(world)
        async with session_scope() as session:
            session.add(MailboxRestore(
                backup_id=backup, tenant_id="acme", address=ANA, folder="x", status="running",
            ))
        world.mail_problem = "down"
        await Mailboxes(world.runner).recover()
        async with session_scope() as session:
            return await session.scalar(select(MailboxRestore.status))

    assert run(work) == "error"


def test_the_next_backup_of_mail_removes_what_was_left(world):
    async def work():
        await a_backup(world)
        await world.runner.enqueue_mail("manual")
        await work_all(world)

    run(work)
    assert world.steps() == ["remove"]


def test_a_backup_in_use_stays(world):
    async def work():
        backup = await a_backup(world)
        world.now = NOON + timedelta(hours=6)
        await world.runner.enqueue_mail("manual")
        await work_all(world)
        await Mailboxes(world.runner).accept("acme", backup, ANA, None, everybody=False)
        with pytest.raises(BackupsNotReady, match="in use"):
            await service.delete_now(world.runner, backup)
        await world.runner.drop_old(NOON + timedelta(days=60))
        async with session_scope() as session:
            from app.models.backup import Backup

            left = await session.get(Backup, backup)
        return left.here_id, left.away_id

    assert all(run(work))


def test_it_comes_from_the_storage_when_it_is_gone_here(world):
    async def gone(world, backup):
        await change(backup, here_id="")

    assert restored(world, before=gone).status == "ok"
    assert world.stores == ["away"]
    assert world.taken[0][0] == "far-snap-2"


def test_what_a_team_sees(world):
    async def work():
        backup = await a_backup(world)
        world.who = {}  # Ana was deleted since.
        world.now = NOON + timedelta(hours=6)
        await world.runner.enqueue_mail("manual")
        await work_all(world)
        boxes = Mailboxes(world.runner)
        async with session_scope() as session:
            answers = SimpleNamespace(
                mine=await boxes.holding(session, "acme", ANA, everybody=False),
                theirs=await boxes.holding(session, "later", ANA, everybody=False),
                all=await boxes.holding(session, "later", ANA, everybody=True),
                domain=await boxes.in_domain(session, "acme", "shop.example", everybody=False),
                other=await boxes.in_domain(session, "acme", "other.example", everybody=False),
                other_all=await boxes.in_domain(session, "acme", "other.example", everybody=True),
            )
        return backup, answers

    backup, seen = run(work)
    assert [(b.id, m.messages) for b, m in seen.mine] == [(backup, 206)] == [
        (b.id, m.messages) for b, m in seen.all
    ]
    assert seen.theirs == [] == seen.other
    assert [m.address for _, m in seen.domain] == [ANA]
    assert [m.address for _, m in seen.other_all] == ["bob@other.example"]
