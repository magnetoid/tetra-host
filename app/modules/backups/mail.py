"""The mail server of this machine: where Mailcow is, and what of it is backed up.

It is copied whole while it runs: every message, the key that opens them, the accounts and the
settings. The messages stay encrypted, so nobody who looks into the backup's folder reads mail.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from app.modules.backups.stores import BackupsNotReady
from app.services.app_databases import found_database
from app.services.docker_engine import DockerEngine, Mount

DOVECOT, MYSQL_SERVICE, REDIS = "dovecot-mailcow", "mysql-mailcow", "redis-mailcow"
# What Mailcow's own compose file calls them. The rest can be made anew: the search index, what a
# virus scanner downloads, sockets.
VOLUMES = {
    "vmail": "vmail-vol-1", "crypt": "crypt-vol-1", "redis": "redis-vol-1",
    "rspamd": "rspamd-vol-1", "postfix": "postfix-vol-1",
}
DUMP = "dump.sql"
# Its settings, certificates and, with ``.git``, which version it is.
_INSTALLED = "mailcow"

# It refuses while it saves by itself, which takes a moment.
_REDIS_SAVES = """export REDISCLI_AUTH="$REDISPASS"
for n in $(seq 1 60); do
  said=$(redis-cli SAVE 2>&1)
  [ "$said" = OK ] && exit 0
  sleep 1
done
echo "Redis didn't save: $said" >&2
exit 1
"""
# ``kind`` is empty for people's mailboxes. Rooms and things have one.
_WHO = """export MYSQL_PWD="$MYSQL_ROOT_PASSWORD"
exec "$(command -v mariadb || command -v mysql)" -uroot -N -B "$MYSQL_DATABASE" -e "
SELECT m.username, COALESCE(q.messages, 0), COALESCE(q.bytes, 0), m.quota
FROM mailbox m LEFT JOIN quota2 q ON q.username = m.username WHERE m.kind = '' ORDER BY 1"
"""


@dataclass(frozen=True, slots=True)
class MailServer:
    stack: str
    folder: str  # Where Mailcow was installed.
    volumes: dict[str, str]  # "vmail": Docker's name of it.


@dataclass(frozen=True, slots=True)
class HeldMailbox:
    address: str
    messages: int
    bytes: int
    quota_bytes: int  # 0: no limit.


async def find(engine: DockerEngine) -> MailServer | None:
    stacks = await engine.stacks_with(DOVECOT)
    if not stacks:
        return None
    if len(stacks) > 1:
        raise BackupsNotReady("There is more than one Mailcow on this server, so none is backed up.")
    [(stack, folder)] = stacks.items()
    if not folder.startswith("/"):
        raise BackupsNotReady("Docker doesn't say in which folder Mailcow was installed.")
    there = await engine.volumes_of(stack)
    # Docker would make a volume that is missing, and an empty one would be backed up as good.
    if missing := [name for name in VOLUMES.values() if name not in there]:
        raise BackupsNotReady(f"Mailcow doesn't have all its volumes: {', '.join(missing)}.")
    return MailServer(stack, folder, {name: there[made] for name, made in VOLUMES.items()})


async def copy_into(folder: Path, engine: DockerEngine, server: MailServer) -> None:
    """What has to be written out first, and the empty folders where restic sees the rest."""
    for name in (*VOLUMES, _INSTALLED):
        (folder / name).mkdir()
    await engine.exec_output(server.stack, REDIS, _REDIS_SAVES)
    database = found_database("mariadb", {}, [])
    assert database is not None
    await engine.exec_to_file(server.stack, MYSQL_SERVICE, database.dump_script, str(folder / DUMP))


def folders_inside(server: MailServer, source: str) -> list[Mount]:
    return [
        *(Mount(volume, f"{source}/{name}", True) for name, volume in server.volumes.items()),
        Mount(server.folder, f"{source}/{_INSTALLED}", True),
    ]


def messages_in(server: MailServer, source: str) -> Mount:
    """The messages alone, as they stand in a backup of ``source``."""
    return Mount(server.volumes["vmail"], f"{source}/vmail", True)


async def mailboxes(engine: DockerEngine, server: MailServer) -> list[HeldMailbox]:
    held = []
    for line in (await engine.exec_output(server.stack, MYSQL_SERVICE, _WHO)).splitlines():
        try:
            address, messages, size, quota = line.split("\t")
            held.append(HeldMailbox(address, int(messages), int(size), int(quota)))
        except ValueError as exc:
            raise BackupsNotReady("Mailcow's list of mailboxes couldn't be read.") from exc
    return held


def absent(on_disk: Iterable[str], in_backup: Iterable[str]) -> int:
    """How many messages are on the disk but not in the backup, from the paths of both.

    A message that is moved or marked as read gets another name at that moment, and restic leaves
    it out without a word when that happens between its two looks."""
    return len(_messages(on_disk) - _messages(in_backup))


def _messages(paths: Iterable[str]) -> set[tuple[str, str, str]]:
    """Whose each message is, and the part of its file's name that never changes."""
    found = set()
    for path in paths:
        parts = path.split("/")  # "", source, vmail, domain, name, Maildir, …, cur, file
        if len(parts) > 6 and parts[-2] in ("cur", "new") and not parts[3].startswith("_"):
            found.add((parts[3], parts[4], parts[-1].partition(":2,")[0]))
    return found
