"""Mail with a real Mailcow, Dovecot and restic: GitHub's machines run this (`mail.yml`), on a
Mailcow that `scripts/ci/mailcow.sh` puts up and that is thrown away afterwards.

These say what the panel's backups of mail are built on: that a mail server is copied whole while it
runs, and that Dovecot's own import opens the encrypted messages of a backup. They ask Docker, restic
and Dovecot themselves, so that a new Mailcow that breaks something is told from a panel that does.
The last one does all of it with the panel's own code.
"""

import asyncio
import hashlib
import imaplib
import json
import os
import re
import shlex
import ssl
import subprocess
import threading
import time
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from backup_helpers import a_team, all_backups, change, ready

from app.cache import TTLCache
from app.config import get_settings
from app.db import close_db, init_db, session_scope
from app.models import BackupMailbox, MailboxRestore, TenantResource
from app.modules.backups import begun, stores
from app.modules.backups.mailboxes import Mailboxes
from app.modules.backups.runner import BackupRunner
from app.services.app_databases import found_database
from app.services.docker_engine import Mount
from app.services.mailcow import MailcowClient
from app.services.restic import IMAGE, SOURCE, Repo

pytestmark = pytest.mark.skipif(
    os.environ.get("TETRA_REAL_MAILCOW") != "1", reason="needs a Mailcow that it may fill with tests"
)

STACK = "mailcowtrial"
DOMAIN = "shop.example"
PASSWORD = "Only-for-a-trial-2026"
BACK = "Restored 20 Dec"
VOLUMES = ("vmail", "crypt", "redis", "rspamd", "postfix")
STAGING = "_restored/trial"
MB = 1024**2
BUSY = f"/var/vmail/{DOMAIN}/bob/Maildir/.Busy"
MOVING = 15000
# Marks every message as read, and as not read, and so on.
MOVER = (
    "chdir shift; my $all = shift; my $read = 0; until (-e \"/tmp/stop\") {"
    " for my $n (1..$all) { my $name = \"1766.M$n.busy:2,\";"
    " $read ? rename(\"${name}S\", $name) : rename($name, \"${name}S\") } $read = !$read }"
)
# "Računi", as IMAP writes it.
ACCENTED = "Ra&AQ0-uni"


def found(what: str, value: object) -> None:
    """For the plan's findings, read from the log of the run."""
    print(f"FOUND {what}: {value}", flush=True)


def docker(*args: str, given: bytes | None = None, code: int | None = 0) -> subprocess.CompletedProcess:
    done = subprocess.run(["docker", *args], input=given, capture_output=True, check=False)
    if code is not None:
        assert done.returncode == code, (args, done.stdout[-2000:], done.stderr[-2000:])
    return done


def inside(service: str, script: str, *, code: int | None = 0) -> subprocess.CompletedProcess:
    return docker("compose", "-p", STACK, "exec", "-T", service, "sh", "-c", script, code=code)


def dovecot(script: str, *, code: int | None = 0) -> str:
    done = inside("dovecot-mailcow", script, code=code)
    return done.stdout.decode()


def database(statement: str) -> list[list[str]]:
    script = (
        'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mariadb -uroot -N -B "$MYSQL_DATABASE" -e '
        + shlex.quote(statement)
    )
    return [line.split("\t") for line in inside("mysql-mailcow", script).stdout.decode().splitlines()]


def mailcow(ask) -> object:
    async def with_client():
        async with httpx.AsyncClient(timeout=60) as http:
            return await ask(MailcowClient(
                base_url=os.environ["MAILCOW_URL"], api_key=os.environ["MAILCOW_API_KEY"],
                http_client=http, cache=TTLCache(),
            ))

    return asyncio.run(with_client())


def volume(name: str) -> str:
    return f"{STACK}_{name}-vol-1"


# ── People, who read their mail over IMAP like anybody ───────────────────────


@dataclass(frozen=True, slots=True)
class Message:
    flags: tuple[str, ...]
    date: str
    digest: str


@dataclass(frozen=True, slots=True)
class Person:
    name: str

    @property
    def address(self) -> str:
        return f"{self.name}@{DOMAIN}"

    def sign_in(self) -> imaplib.IMAP4_SSL:
        insecure = ssl.create_default_context()
        insecure.check_hostname, insecure.verify_mode = False, ssl.CERT_NONE
        for attempt in range(12):
            try:
                imap = imaplib.IMAP4_SSL("127.0.0.1", 993, ssl_context=insecure, timeout=60)
                imap.login(self.address, PASSWORD)
                return imap
            except (imaplib.IMAP4.error, OSError) as exc:
                problem = exc
                time.sleep(5)
        raise AssertionError(f"{self.address} couldn't sign in: {problem}")

    def put(self, folder: str, letters: list[bytes], flags: str = "") -> None:
        imap = self.sign_in()
        imap.create(f'"{folder}"')
        for n, letter in enumerate(letters):
            when = imaplib.Time2Internaldate(1_766_000_000 + n * 60)
            answer, said = imap.append(f'"{folder}"', flags, when, letter)
            assert answer == "OK", (folder, said)
        imap.logout()

    def read(self) -> dict[str, dict[int, Message]]:
        """Everything in the mailbox: by folder and by the number that IMAP gives a message."""
        imap = self.sign_in()
        everything = {}
        _, rows = imap.list()
        for row in rows:
            name = re.search(rb'"/" "?(.+?)"?$', row).group(1).decode()
            if rb"\NoSelect" in row or rb"\Noselect" in row or name.startswith("Shared"):
                continue
            imap.select(f'"{name}"', readonly=True)
            _, parts = imap.uid("FETCH", "1:*", "(FLAGS INTERNALDATE BODY.PEEK[])")
            messages = {}
            for part in parts or []:
                if not isinstance(part, tuple):
                    continue
                about = part[0].decode()
                flags = re.search(r"FLAGS \((.*?)\)", about).group(1).split()
                messages[int(re.search(r"UID (\d+)", about).group(1))] = Message(
                    tuple(sorted(f for f in flags if f != "\\Recent")),
                    re.search(r'INTERNALDATE "(.*?)"', about).group(1),
                    hashlib.sha256(part[1]).hexdigest(),
                )
            everything[name] = messages
        imap.logout()
        return everything

    def empty(self) -> None:
        imap = self.sign_in()
        for name, messages in self.read().items():
            if messages:
                imap.select(f'"{name}"')
                imap.uid("STORE", "1:*", "+FLAGS", r"(\Deleted)")
                imap.expunge()
        imap.logout()


def as_bags(mailbox: dict[str, dict[int, Message]], below: str = "") -> dict[str, Counter]:
    """What is in each folder, without the numbers, which are new in a new folder."""
    start = f"{below}/" if below else ""
    return {
        name.removeprefix(start): Counter(messages.values())
        for name, messages in mailbox.items() if messages and name.startswith(start)
    }


def letter(n: int, *, size: int = 0) -> bytes:
    head = (
        f"From: shop@{DOMAIN}\r\nTo: someone@{DOMAIN}\r\nSubject: Order {n}\r\n"
        f"Message-ID: <{n}.{size}@{DOMAIN}>\r\nDate: Sat, 20 Dec 2026 12:00:00 +0000\r\n"
        "MIME-Version: 1.0\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
    )
    body = f"The secret word of letter {n} is crocodile. Dobar dan, čaršijo.\r\n"
    lines = hashlib.sha256(str(n).encode()).hexdigest() + "\r\n"
    filler = "".join(
        hashlib.sha256(f"{n}.{i}".encode()).hexdigest() + "\r\n" for i in range(size // 66)
    )
    return (head + body + lines + filler).encode()


ana, bob, carl, dora = Person("ana"), Person("bob"), Person("carl"), Person("dora")


# ── The mail server, and one backup of it made while mail moves ─────────────


@pytest.fixture(scope="session")
def server() -> None:
    async def make(client: MailcowClient) -> None:
        await client.create_domain(DOMAIN, quota_mb=10240, max_quota_mb=2048, def_quota_mb=1024)
        for person, quota_mb in ((ana, 1024), (bob, 1024), (carl, 1), (dora, 100)):
            await client.create_mailbox(person.name, DOMAIN, password=PASSWORD, quota_mb=quota_mb)
        if not await client.get_dkim(DOMAIN):
            await client.generate_dkim(DOMAIN)

    mailcow(make)
    ana.put("INBOX", [letter(n) for n in range(120)])
    ana.put("INBOX", [letter(500, size=5 * MB)], r"(\Seen \Flagged)")
    ana.put("Sent", [letter(n) for n in range(200, 240)], r"(\Seen)")
    ana.put("Work/2026", [letter(n) for n in range(300, 340)], r"(\Seen \Answered)")
    ana.put(ACCENTED, [letter(n) for n in range(400, 405)])
    # A name with a dot is written differently on the disk, where a dot parts folders.
    ana.put("example.com", [letter(n) for n in range(410, 413)])
    ana.put("a/b", [letter(420)])
    ana.put("a.b", [letter(421), letter(422)])
    dora.put("INBOX", [letter(n) for n in range(600, 610)])
    dovecot(f"doveadm acl set -u {ana.address} Sent user={bob.address} lookup read")
    # A mailbox has no folder on the disk before its first message or sign-in.
    bob.put("INBOX", [letter(650)])
    carl.put("INBOX", [letter(700, size=300_000)])
    # As from before Mailcow encrypted anything: files that somebody could read.
    where = f"/var/vmail/{DOMAIN}/ana/Maildir/cur"
    for n in range(800, 805):
        raw = letter(n).replace(b"\r\n", b"\n")
        name = f"17660{n}00.M{n}P1.old,S={len(raw)},W={len(letter(n))}:2,S"
        docker(
            "compose", "-p", STACK, "exec", "-T", "-u", "vmail", "dovecot-mailcow", "sh", "-c",
            f"cat > {shlex.quote(f'{where}/{name}')}", given=raw,
        )
    found("the mail of ana", dovecot(f"doveadm user -f mail {ana.address}").strip())
    found("dovecot", dovecot("dovecot --version").strip())


@dataclass(frozen=True, slots=True)
class Copied:
    snapshot: str
    store: Path
    ana: dict[str, dict[int, Message]]
    dora: dict[str, dict[int, Message]]

    def restic(self, *args: str, mounts: tuple[str, ...] = (), code: int | None = 0):
        options = [part for mount in mounts for part in ("--mount", mount)]
        return docker(
            "run", "--rm", "--network", "none", "-e", "RESTIC_PASSWORD=trial", "-e",
            "RESTIC_REPOSITORY=/repo", "-v", f"{self.store}:/repo", *options, IMAGE, *args, code=code,
        )


def messages_in(paths: str) -> set[tuple[str, str]]:
    """The messages among these files: whose, and the part of the name that never changes."""
    messages = set()
    for path in paths.splitlines():
        parts = path.split("/")  # "", source, vmail, domain, person, Maildir, …, cur, name
        if len(parts) > 7 and parts[-2] in ("cur", "new"):
            messages.add((f"{parts[4]}@{parts[3]}", parts[-1].split(":2,")[0]))
    return messages


def errors_in(said: bytes) -> list[dict]:
    lines = []
    for line in said.decode(errors="replace").splitlines():
        try:
            told = json.loads(line)
        except ValueError:
            continue
        if isinstance(told, dict) and told.get("message_type") == "error":
            lines.append(told)
    return lines


@pytest.fixture(scope="session")
def copied(server, tmp_path_factory) -> Iterator[Copied]:
    store, work = tmp_path_factory.mktemp("store"), tmp_path_factory.mktemp("work")
    copy = Copied("", store, ana.read(), dora.read())
    copy.restic("init")
    inside("redis-mailcow", 'redis-cli -a "$REDISPASS" --no-auth-warning SAVE')
    dump = found_database("mariadb:10.11", {}, [])
    (work / "dump.sql").write_bytes(inside("mysql-mailcow", dump.dump_script).stdout)
    for name in VOLUMES:
        (work / name).mkdir()
    dovecot(
        f"mkdir -p {BUSY}/cur {BUSY}/new {BUSY}/tmp && cd {BUSY}/cur && "
        f"for n in $(seq 1 {MOVING}); do echo \"Subject: $n\" > 1766.M$n.busy:2, ; done; "
        f"chown -R vmail:vmail /var/vmail/{DOMAIN}/bob"
    )
    mounts = (
        f"type=bind,source={work},target=/source,readonly",
        *(f"type=volume,source={volume(v)},target=/source/{v},readonly" for v in VOLUMES),
    )

    def one_pass() -> tuple[str, int, int]:
        """The snapshot, how it ended, and how many messages are on the disk but not in it."""
        done = copy.restic("backup", "--json", "--host", "mail", "/source", mounts=mounts, code=None)
        made = next(
            json.loads(line) for line in reversed(done.stdout.decode().splitlines())
            if '"summary"' in line
        )
        errors = errors_in(done.stderr)
        by_phase = Counter(line["during"] for line in errors)
        archival = [line for line in errors if line["during"] == "archival"]
        listed = docker(
            "run", "--rm", "--mount", mounts[1], "--entrypoint", "find", IMAGE,
            "/source/vmail", "-type", "f", code=None,
        )
        told = listed.stderr.decode().splitlines()
        found("find", (listed.returncode, len(told), told[:1]))
        assert all(line.lower().endswith("no such file or directory") for line in told), told[:3]
        on_disk = messages_in(listed.stdout.decode())
        inside_it = messages_in(
            copy.restic("ls", "--recursive", made["snapshot_id"], "/source/vmail").stdout.decode()
        )
        absent = len(on_disk - inside_it)
        found("one pass", (done.returncode, dict(by_phase), json.dumps(archival[:2]), absent))
        assert done.returncode in (0, 3)
        assert (done.returncode == 3) == bool(archival)
        return made["snapshot_id"], done.returncode, absent

    # Names change all the time, as when somebody reads and sorts mail, only much faster.
    mover = threading.Thread(target=lambda: dovecot(
        f"rm -f /tmp/stop; perl -e '{MOVER}' {BUSY}/cur {MOVING}"
    ))
    mover.start()
    try:
        time.sleep(1)
        moved = [one_pass() for _ in range(4)]
    finally:
        dovecot("touch /tmp/stop")
        mover.join()
    found("messages that restic left out without an error", [absent for _, code, absent in moved if not code])
    snapshot, _, absent = one_pass()
    assert absent == 0, "a pass over mail that stands still has all of it"
    yield Copied(snapshot, store, copy.ana, copy.dora)


def staged(copied: Copied, person: Person, name: str = STAGING) -> str:
    """The person's files from the backup, in a folder of their own beside the live mail."""
    dovecot(f"install -d -o vmail -g vmail -m 700 /var/vmail/_restored /var/vmail/{name}")
    copied.restic(
        "restore", f"{copied.snapshot}:/source/vmail/{DOMAIN}/{person.name}/Maildir",
        "--target", "/target",
        mounts=(f"type=volume,source={volume('vmail')},target=/target,volume-subpath={name}",),
    )
    return f"/var/vmail/{name}"


def bring_back(folder: str, person: Person, *, into: str = BACK) -> subprocess.CompletedProcess:
    """Without the plugins for quota and sharing. With the first a mailbox that gets full makes
    doveadm crash halfway, and with the second the sharing of today would become that of then."""
    location = f"maildir:{folder}:INDEX=MEMORY:BROKENCHAR=^"
    done = inside(
        "dovecot-mailcow",
        f"doveadm -o plugin/acl= -o plugin/quota= import -u {shlex.quote(person.address)} -s "
        f"{shlex.quote(location)} {shlex.quote(into)} all",
        code=None,
    )
    dovecot(f"doveadm quota recalc -u {shlex.quote(person.address)}")
    return done


def shared_with(person: Person) -> tuple[list[str], str]:
    names = dovecot(f"doveadm mailbox list -u {person.address}").splitlines()
    return (
        sorted(n for n in names if n.startswith("Shared/")),
        dovecot("grep -v '^[0-9]*$' /var/vmail/shared-mailboxes.db | sort || true"),
    )


def quota_of(person: Person) -> list[str]:
    return database(f"SELECT bytes, messages FROM quota2 WHERE username = '{person.address}'")[0]


# ── What the panel relies on ─────────────────────────────────────────────────


def test_mail_is_encrypted_on_the_disk(server):
    where = f"/var/vmail/{DOMAIN}/ana/Maildir"
    readable = dovecot(f"grep -rl crocodile {where} || true").split()
    every = int(dovecot(f"find {where} -type f -path '*/cur/*' -o -type f -path '*/new/*' | wc -l"))
    assert every == 217
    assert len(readable) == 5 and all(".old," in name for name in readable)
    mailbox = ana.read()
    assert len(mailbox["INBOX"]) == 126
    assert hashlib.sha256(letter(500, size=5 * MB)).hexdigest() in {m.digest for m in mailbox["INBOX"].values()}


def test_a_running_mail_server_is_copied_whole(copied):
    listed = copied.restic("ls", copied.snapshot).stdout.decode().splitlines()
    for wanted in (
        "/source/dump.sql", "/source/crypt/ecprivkey.pem", "/source/crypt/ecpubkey.pem",
        "/source/redis/dump.rdb",
    ):
        assert wanted in listed, wanted
    of_ana = [
        name for name in listed
        if name.startswith(f"/source/vmail/{DOMAIN}/ana/Maildir/") and re.search(r"/(cur|new)/.", name)
    ]
    assert len(of_ana) == 217


def test_the_accounts_and_the_signing_keys_come_with_it(copied, tmp_path):
    keys = copied.restic("dump", copied.snapshot, "/source/redis/dump.rdb").stdout
    assert b"DKIM_PRIV_KEYS" in keys and DOMAIN.encode() in keys
    dump = tmp_path / "dump.sql"
    dump.write_bytes(copied.restic("dump", copied.snapshot, "/source/dump.sql").stdout)
    docker("run", "-d", "--name", "trial-db", "-e", "MARIADB_ROOT_PASSWORD=x", "mariadb:10.11")
    try:
        for _ in range(60):
            if not docker(
                "exec", "trial-db", "mariadb-admin", "ping", "-h127.0.0.1", "--protocol=tcp", "--silent",
                code=None,
            ).returncode:
                break
            time.sleep(1)
        restore = found_database("mariadb:10.11", {}, []).restore_script
        docker("exec", "-i", "trial-db", "sh", "-c", restore, given=dump.read_bytes())
        # The dump brought Mailcow's own password for root.
        password = dict(
            line.split("=", 1)
            for line in Path("/opt/mailcow-trial/mailcow.conf").read_text().splitlines()
            if "=" in line and not line.startswith("#")
        )["DBROOT"]
        names = docker(
            "exec", "-e", f"MYSQL_PWD={password}", "trial-db", "mariadb", "-uroot", "-N", "-B",
            "mailcow", "-e", "SELECT username FROM mailbox ORDER BY 1",
        ).stdout.decode().split()
    finally:
        docker("rm", "-f", "trial-db")
    assert [f"{p.name}@{DOMAIN}" for p in (ana, bob, carl, dora)] == names


def test_who_is_in_it_is_known_from_the_database(server):
    rows = database(
        "SELECT m.username, COALESCE(q.messages, 0), COALESCE(q.bytes, 0), m.quota, CONCAT('[', m.kind, ']')"
        " FROM mailbox m LEFT JOIN quota2 q ON q.username = m.username ORDER BY 1"
    )
    found("mailboxes in the database", rows)
    by_name = {row[0]: row[1:] for row in rows}
    assert set(by_name) == {p.address for p in (ana, bob, carl, dora)}
    assert by_name[dora.address][0] == "10"
    assert int(by_name[ana.address][2]) == 1024 * MB
    assert {row[3] for row in by_name.values()} == {"[]"}


def test_the_import_opens_encrypted_messages_and_leaves_the_rest_alone(copied):
    before = as_bags(copied.ana)
    assert {name: sum(bag.values()) for name, bag in before.items()} == {
        "INBOX": 126, "Sent": 40, "Work/2026": 40, ACCENTED: 5, "example.com": 3, "a/b": 1, "a.b": 2,
    }
    ana.empty()
    ana.put("INBOX", [letter(n) for n in range(900, 903)], r"(\Seen)")
    now, others = ana.read(), bob.read()
    assert as_bags(now).keys() == {"INBOX"}
    shared = shared_with(bob)
    found("what ana shares with bob", shared)
    # What comes back fills it to more than 80 percent, for which Mailcow writes people a message.
    database(f"UPDATE mailbox SET quota = {6 * MB} WHERE username = '{ana.address}'")
    dovecot("doveadm auth cache flush")

    done = bring_back(staged(copied, ana), ana)
    found("import", (done.returncode, done.stdout[-500:], done.stderr[-1500:]))
    assert done.returncode == 0
    assert shared_with(bob) == shared

    after = ana.read()
    found("folders afterwards", sorted(after))
    back = {name.replace("^2e", "."): bag for name, bag in as_bags(after, below=BACK).items()}
    assert back.keys() == before.keys()
    for name, bag in before.items():
        assert back[name] == bag, name
    assert {k: v for k, v in after.items() if not k.startswith(BACK)} == now
    assert bob.read() == others

    listed = dovecot(f"doveadm mailbox list -u {ana.address}").splitlines()
    assert f"{BACK}/INBOX" in listed, listed
    count = dovecot(
        f"doveadm -f tab mailbox status -u {ana.address} -t messages {shlex.quote(BACK)} "
        f"{shlex.quote(BACK + '/*')}"
    )
    found("how many came back", repr(count))
    assert "217" in count
    found("quota after the import, counted anew", quota_of(ana))
    assert quota_of(ana)[1] == "220"
    found("which programs are there", dovecot("command -v pgrep pkill timeout setsid || true").split())


def test_a_second_time_into_the_same_folder(copied):
    """Whether Dovecot skips what is there already decides whether a folder may be used twice."""
    done = bring_back(staged(copied, ana, "_restored/again"), ana)
    bags = as_bags(ana.read(), below=BACK)
    found("the same folder twice", (done.returncode, {k: sum(v.values()) for k, v in bags.items()}))


def test_a_full_mailbox(copied):
    """The panel looks for room itself, since nothing else does without the plugin for quota."""
    done = bring_back(staged(copied, ana, "_restored/full"), carl)
    mailbox = carl.read()
    found("import into a full mailbox", (done.returncode, done.stdout[-500:], done.stderr[-1500:]))
    found("what is in it", {name: len(messages) for name, messages in mailbox.items()})
    found("its quota", quota_of(carl))
    assert done.returncode == 0
    assert len(mailbox["INBOX"]) == 1


def test_a_deleted_mailbox_comes_back(copied):
    mailcow(lambda client: client.delete_mailbox(dora.address))
    left = dovecot(f"ls /var/vmail/{DOMAIN} /var/vmail/_garbage")
    found("after deleting a mailbox", left.split())
    mailcow(lambda client: client.create_mailbox(dora.name, DOMAIN, password=PASSWORD, quota_mb=100))
    done = bring_back(staged(copied, dora, "_restored/dora"), dora)
    found("import into a new mailbox", (done.returncode, done.stderr[-1500:]))
    assert done.returncode == 0
    assert as_bags(dora.read(), below=BACK) == as_bags(copied.dora)


def test_a_folder_that_is_not_in_the_backup(copied):
    dovecot("install -d -o vmail -g vmail -m 700 /var/vmail/_restored/nobody")
    done = copied.restic(
        "restore", f"{copied.snapshot}:/source/vmail/{DOMAIN}/nobody/Maildir", "--target", "/target",
        mounts=(f"type=volume,source={volume('vmail')},target=/target,volume-subpath=_restored/nobody",),
        code=None,
    )
    found("a folder that isn't in the backup", (done.returncode, done.stderr[-500:]))
    assert done.returncode != 0


def test_a_folder_that_nobody_made():
    done = docker(
        "run", "--rm", "--mount",
        f"type=volume,source={volume('vmail')},target=/target,volume-subpath=_restored/not-made",
        IMAGE, "version", code=None,
    )
    found("a folder that nobody made", (done.returncode, done.stderr[-500:]))
    assert done.returncode != 0
    assert "not-made" not in dovecot("find /var/vmail -name not-made")


def test_nothing_else_of_the_mail_is_seen_or_left(copied):
    seen = docker(
        "run", "--rm", "--entrypoint", "sh", "--mount",
        f"type=volume,source={volume('vmail')},target=/target,volume-subpath={STAGING}", IMAGE,
        "-c", "cd /target/.. && ls -d /target/* && find / -path /proc -prune -o -name ana -print",
    ).stdout.decode()
    assert "/ana" not in seen
    dovecot("rm -rf /var/vmail/_restored")
    assert "_restored" not in dovecot("ls -A /var/vmail")


# ── The panel itself ─────────────────────────────────────────────────────────


def test_the_panel_backs_it_up_and_brings_ana_back(server, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "backup_dir", str(tmp_path / "store"))
    monkeypatch.setattr(get_settings(), "backup_work_dir", str(tmp_path / "work"))
    monkeypatch.setattr(get_settings(), "backup_keep_free_gb", 0)

    def elsewhere(*args) -> Repo:
        folder = tmp_path / "elsewhere" / (args[-2] or "panel")
        folder.mkdir(parents=True, exist_ok=True)
        return Repo(location="/repo", password=args[-1], folder=folder)

    monkeypatch.setattr(stores, "away", elsewhere)
    # The tests before this one gave ana little room and many folders.
    database(f"UPDATE mailbox SET quota = {1024 * MB} WHERE username = '{ana.address}'")
    dovecot("doveadm auth cache flush")
    ana.empty()
    ana.put("INBOX", [letter(n) for n in range(1000, 1030)], r"(\Seen)")
    ana.put("example.com", [letter(n) for n in range(1030, 1033)])
    ana.put("plain/with.dot", [letter(1033)])
    ana.put("one.two/three.four", [letter(1034), letter(1035)], r"(\Flagged)")
    ana.put(ACCENTED, [letter(1036)])
    asyncio.run(_there_and_back(tmp_path))

    assert "_restored" not in dovecot("ls -A /var/vmail")
    left = docker("ps", "--all", "--quiet", "--filter", f"ancestor={IMAGE}").stdout.decode()
    assert left == "", "a container of the panel is left"


async def _there_and_back(work: Path) -> None:
    before = as_bags(ana.read())
    kept = {name: bag for name, bag in before.items() if not name.startswith("Restored")}
    assert kept.keys() == {"INBOX", "example.com", "plain/with.dot", "one.two/three.four", ACCENTED}
    await init_db()
    try:
        await ready()
        tenant, _ = await a_team()
        async with session_scope() as session:
            session.add(TenantResource(
                tenant_id=tenant, provider="mailcow", resource_type="mail_domain", external_id=DOMAIN,
            ))
        runner = BackupRunner()
        boxes = Mailboxes(runner)
        made = await runner.enqueue_mail("manual")
        while await runner.work():
            pass
        (backup,) = [b for b in await all_backups() if b.id == made.id]
        found("the panel's backup", (backup.status, backup.error, backup.note, backup.size_bytes))
        assert (backup.status, backup.away_status, backup.note) == ("ok", "ok", ""), backup.away_error
        async with session_scope() as session:
            held = await session.get(BackupMailbox, (made.id, ana.address))
        assert (held.tenant_id, held.messages) == (tenant, sum(map(Counter.total, before.values())))

        # What a stopped backup leaves goes, and nothing else does.
        repos = await stores.stores_of("mail")
        (note := work / "note").mkdir()
        (note / "stray").write_text("a pass that nobody wrote down")
        for repo, good in ((repos.here, backup.here_id), (repos.away, backup.away_id)):
            tag = [begun.begin(made.id)]
            stray = (await runner.restic.backup(repo, Mount(str(note), SOURCE, True), tag, host="mail")).id
            assert {good, stray} <= {i for i, _ in await runner.restic.snapshots(repo)}
            await runner.forget_strays()
            assert [i for i, _ in await runner.restic.snapshots(repo)] == [good]
        await boxes.look_first(made.id, ana.address)

        # From this server first, then from the storage alone.
        for only_away in (False, True):
            if only_away:
                await change(made.id, here_id="")
            wanted = await boxes.accept(tenant, made.id, ana.address, None, everybody=False)
            await boxes.run(wanted.id)
            async with session_scope() as session:
                done = await session.get(MailboxRestore, wanted.id)
            found("the panel's restore", (done.status, done.error, done.folder, done.messages))
            assert (done.status, done.error, done.messages) == ("ok", "", held.messages)
            now = ana.read()
            assert as_bags(now, below=done.folder) == before
            assert {k: v for k, v in as_bags(now).items() if not k.startswith("Restored")} == kept
            assert int(quota_of(ana)[1]) == sum(map(len, now.values()))
    finally:
        await close_db()
