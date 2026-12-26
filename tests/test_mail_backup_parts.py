"""Where Mailcow is on this server, and what of it is copied."""

import asyncio
import json
from pathlib import Path

import pytest

from app.modules.backups import mail
from app.modules.backups.mail import HeldMailbox, MailServer
from app.modules.backups.stores import BackupsNotReady
from app.services.docker_engine import DockerEngine, DockerEngineError

SERVER = MailServer("post", "/opt/post", {name: f"post_{name}" for name in mail.VOLUMES})


class Docker:
    """A server where Mailcow runs, and what was asked of it."""

    def __init__(self, *, stacks=(("post", "/opt/post"),), volumes=tuple(mail.VOLUMES.values()), says=""):
        self.stacks, self.volumes, self.says = stacks, volumes, says
        self.scripts = []
        self.engine = DockerEngine(runner=self._run, pipe_runner=self._pipe)

    async def _run(self, argv, stdin, env):
        if argv[1] == "ps":
            lines = [json.dumps({"stack": s, "folder": f}) for s, f in self.stacks]
            return 0, "\n".join(lines), ""
        if argv[1] == "volume":
            return 0, "\n".join(json.dumps({"volume": v, "name": f"post_{v}"}) for v in self.volumes), ""
        assert "exec" in argv, argv
        self.scripts.append((argv[-4], argv[-1]))
        return (1, "", self.says.strip("!")) if self.says.startswith("!") else (0, self.says, "")

    async def _pipe(self, argv, source, target):
        self.scripts.append((argv[-4], argv[-1]))
        Path(target).write_text("dump of everything")
        return 0, ""


def run(work):
    return asyncio.run(work)


def test_it_is_found_by_its_labels():
    found = run(mail.find(Docker().engine))
    assert (found.stack, found.folder) == ("post", "/opt/post")
    assert found.volumes == {
        "vmail": "post_vmail-vol-1", "crypt": "post_crypt-vol-1", "redis": "post_redis-vol-1",
        "rspamd": "post_rspamd-vol-1", "postfix": "post_postfix-vol-1",
    }


def test_no_mailcow_is_no_problem():
    assert run(mail.find(Docker(stacks=()).engine)) is None


def test_two_are_refused():
    with pytest.raises(BackupsNotReady) as refused:
        run(mail.find(Docker(stacks=(("post", "/a"), ("other", "/b"))).engine))
    assert str(refused.value) == (
        "There is more than one Mailcow on this server, so none is backed up."
    )


def test_one_without_its_volumes_is_refused():
    some = [v for v in mail.VOLUMES.values() if "crypt" not in v]
    with pytest.raises(BackupsNotReady, match="crypt-vol-1"):
        run(mail.find(Docker(volumes=some).engine))


@pytest.mark.parametrize("folder", ["", "relative/one"])
def test_one_whose_folder_is_not_known_is_refused(folder):
    with pytest.raises(BackupsNotReady, match="folder"):
        run(mail.find(Docker(stacks=(("post", folder),)).engine))


def test_what_is_copied(tmp_path):
    run(mail.copy_into(tmp_path, Docker().engine, SERVER))
    folders = {"vmail", "crypt", "redis", "rspamd", "postfix", "mailcow"}
    assert {p.name for p in tmp_path.iterdir()} == {"dump.sql", *folders}
    assert (tmp_path / "dump.sql").read_text() == "dump of everything"
    inside = mail.folders_inside(SERVER, "/source")
    assert {m.target for m in inside} == {f"/source/{name}" for name in folders}
    assert all(m.read_only for m in inside)
    assert {m.source for m in inside} == {*SERVER.volumes.values(), "/opt/post"}


def test_redis_saves_before_the_copy(tmp_path):
    docker = Docker()
    run(mail.copy_into(tmp_path, docker.engine, SERVER))
    services = [service for service, _ in docker.scripts]
    assert services == ["redis-mailcow", "mysql-mailcow"]
    script = docker.scripts[0][1]
    assert "SAVE" in script and 'REDISCLI_AUTH="$REDISPASS"' in script and " -a " not in script


def test_a_redis_that_does_not_save_stops_the_backup(tmp_path):
    with pytest.raises(DockerEngineError, match="no space"):
        run(mail.copy_into(tmp_path, Docker(says="!no space").engine, SERVER))


def test_who_is_in_it():
    docker = Docker(says="ana@shop.example\t206\t5230855\t1073741824\nbob@shop.example\t0\t0\t0\n")
    assert run(mail.mailboxes(docker.engine, SERVER)) == [
        HeldMailbox("ana@shop.example", 206, 5230855, 1073741824),
        HeldMailbox("bob@shop.example", 0, 0, 0),
    ]
    service, script = docker.scripts[0]
    assert service == "mysql-mailcow" and "-p" not in script.split()
    assert run(mail.mailboxes(Docker().engine, SERVER)) == []


def test_an_answer_that_makes_no_sense_is_said_in_words():
    with pytest.raises(BackupsNotReady):
        run(mail.mailboxes(Docker(says="ERROR something\n").engine, SERVER))


def test_messages_that_are_on_the_disk_and_not_in_the_backup():
    box = "/source/vmail/shop.example/ana/Maildir"
    on_disk = [
        f"{box}/cur/1.a:2,S", f"{box}/new/2.b", f"{box}/.Sent/cur/3.c:2,", f"{box}/.Work/cur/4.d:2,",
        # Not messages: the list of a folder, one that is still written, what was deleted.
        f"{box}/dovecot-uidlist", f"{box}/tmp/5.e",
        "/source/vmail/_garbage/1_ana/Maildir/cur/6.f", "/source/vmail/_restored/x/cur/7.g",
        # Somebody else's, with a name that Ana has too.
        "/source/vmail/shop.example/bob/Maildir/cur/1.a:2,S",
    ]
    in_backup = [
        "/source", box, f"{box}/cur", f"{box}/cur/1.a:2,", f"{box}/cur/2.b:2,S", f"{box}/.Sent/cur/3.c:2,",
    ]
    # Ana's first three are there, under another name or in another folder. Two are not.
    there, held = mail.messages_of(on_disk), mail.messages_of(in_backup)
    assert (len(there), len(held)) == (5, 3)
    assert there - held == {("shop.example", "ana", "4.d"), ("shop.example", "bob", "1.a")}
