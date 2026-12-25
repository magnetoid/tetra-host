"""restic in a container: what it is asked, what it may reach, and what people read when it fails."""

import asyncio
import json
from pathlib import Path

import pytest

from app.services.docker_engine import DockerEngine, DockerEngineError, Mount
from app.services.restic import IMAGE, Restic, ResticError, Snapshot, away, here

PASSWORD = "the-password-of-the-store"
KEY = "the-secret-of-the-storage"
SECRETS = (PASSWORD, KEY)
SUMMARY = {
    "message_type": "summary", "snapshot_id": "abc123", "total_files_processed": 3,
    "total_bytes_processed": 2048, "data_added": 512,
}
LOCAL = here(Path("/srv/backups/team-1"), PASSWORD)
REMOTE = away("https://s3.eu.test", "bucket", "key-id", KEY, "team-1", PASSWORD)
SOURCE = Mount("shop_data", "/source", read_only=True)


class Docker:
    """Records what it is asked and answers what the test wants."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    async def __call__(self, argv, stdin, env):
        self.calls.append((argv, env or {}))
        return self.answers.pop(0) if self.answers else (0, "", "")

    @property
    def restic(self):
        return Restic(DockerEngine(runner=self))

    def asked(self, at=-1):
        """The part after the image: what restic itself is told."""
        argv = self.calls[at][0]
        return argv[argv.index(IMAGE) + 1:]


def run(work):
    return asyncio.run(work)


def backup(docker, repo=LOCAL):
    return run(docker.restic.backup(repo, SOURCE, ["backup:b1", "item:files"]))


def test_a_backup_reads_its_source_only_and_answers_what_it_made():
    lines = '{"message_type":"status","percent_done":1}\n' + json.dumps(SUMMARY) + "\n"
    docker = Docker((0, lines, ""))
    assert backup(docker) == Snapshot(id="abc123", files=3, bytes=2048, added=512)
    argv = docker.calls[0][0]
    assert "type=volume,source=shop_data,target=/source,readonly" in argv
    asked = docker.asked()
    assert asked[0] == "backup" and asked[-1] == "/source" and "--json" in asked
    assert "backup:b1" in asked and "item:files" in asked


def test_every_run_is_small_named_and_cleaned_up():
    docker = Docker((0, json.dumps(SUMMARY), ""))
    backup(docker)
    argv = docker.calls[0][0]
    assert argv[:3] == ["docker", "run", "--rm"]
    assert argv[argv.index("--name") + 1].startswith("tetra-backup-")
    assert argv[argv.index("--cpus") + 1] == "1" and argv[argv.index("--memory") + 1] == "1g"
    assert "type=volume,source=tetra-restic-cache,target=/cache" in argv
    assert IMAGE == "restic/restic:0.20.0"


def test_only_work_with_the_storage_reaches_the_network():
    docker = Docker((0, json.dumps(SUMMARY), ""), (0, json.dumps(SUMMARY), ""))
    backup(docker)
    backup(docker, REMOTE)
    networks = [argv[argv.index("--network") + 1] for argv, _ in docker.calls]
    assert networks == ["none", "bridge"]


def test_secrets_are_in_the_environment_and_never_in_an_argument():
    found = json.dumps([{"id": "remote-1"}])
    docker = Docker((0, json.dumps(SUMMARY), ""), (0, "", ""), (0, found, ""))
    backup(docker, REMOTE)
    run(docker.restic.copy(LOCAL, REMOTE, "abc123", "backup:b1"))
    for argv, env in docker.calls:
        assert not [part for part in argv if any(secret in part for secret in SECRETS)]
        assert env["RESTIC_PASSWORD"] == PASSWORD and env["AWS_SECRET_ACCESS_KEY"] == KEY
        passed = {argv[i + 1] for i, part in enumerate(argv) if part == "-e"}
        assert set(env) == passed, "docker passes on exactly what it was given"
    assert docker.calls[1][1]["RESTIC_FROM_PASSWORD"] == PASSWORD


@pytest.mark.parametrize(
    ("code", "says"),
    [
        (3, "Some files couldn't be read."),
        (10, "The backups weren't found there."),
        (12, "The key doesn't fit these backups."),
    ],
)
def test_each_way_to_fail_has_its_words(code, says):
    with pytest.raises(ResticError) as failed:
        backup(Docker((code, json.dumps(SUMMARY), "Fatal: something")))
    assert failed.value.message == says and failed.value.code == code


def test_a_secret_that_restic_prints_is_taken_out():
    with pytest.raises(ResticError) as failed:
        backup(Docker((1, "", f"Fatal: {KEY} and {PASSWORD} were refused")), REMOTE)
    assert "were refused" in failed.value.message
    assert not any(secret in str(failed.value) for secret in SECRETS)


def test_a_backup_without_a_summary_is_a_failure():
    with pytest.raises(ResticError, match="didn't say"):
        backup(Docker((0, "", "")))


def test_docker_that_is_missing_is_said_in_words():
    async def gone(argv, stdin, env):
        raise FileNotFoundError("docker")

    with pytest.raises(DockerEngineError) as failed:
        run(Restic(DockerEngine(runner=gone)).backup(LOCAL, SOURCE, []))
    assert failed.value.code == 503


def test_a_new_store_away_shares_its_pieces_with_the_one_here():
    docker = Docker((10, "", "no repository"), (0, "", ""))
    run(docker.restic.init(REMOTE, like=LOCAL))
    assert docker.asked(0)[0] == "cat"
    assert "--copy-chunker-params" in docker.asked(1)
    assert "type=bind,source=/srv/backups/team-1,target=/from,readonly" in docker.calls[1][0]


def test_a_store_that_exists_is_left_alone():
    docker = Docker((0, "{}", ""))
    run(docker.restic.init(LOCAL))
    assert [argv for argv, _ in docker.calls if "init" in argv] == []


def test_a_store_that_doesnt_open_is_not_made_again():
    docker = Docker((12, "", "wrong password"))
    with pytest.raises(ResticError, match="doesn't fit"):
        run(docker.restic.init(LOCAL))
    assert len(docker.calls) == 1


def test_a_copy_is_found_by_its_tag_as_its_id_is_new():
    docker = Docker((0, "", ""), (0, json.dumps([{"id": "remote-1"}]), ""))
    assert run(docker.restic.copy(LOCAL, REMOTE, "abc123", "backup:b1")) == "remote-1"
    assert docker.asked(0)[0] == "copy" and docker.asked(0)[-1] == "abc123"
    assert docker.asked(1)[0] == "snapshots" and "backup:b1" in docker.asked(1)


def test_a_copy_that_isnt_there_afterwards_is_a_failure():
    with pytest.raises(ResticError, match="isn't there"):
        run(Docker((0, "", ""), (0, "[]", "")).restic.copy(LOCAL, REMOTE, "abc123", "backup:b1"))


def test_a_restore_writes_into_its_target_and_leaves_nothing_newer():
    docker = Docker()
    run(docker.restic.restore(LOCAL, "abc123", Mount("shop_data", "/target")))
    assert "type=volume,source=shop_data,target=/target" in docker.calls[0][0]
    assert docker.asked()[:2] == ["restore", "abc123:/source"]
    assert "--delete" in docker.asked()
    assert "type=bind,source=/srv/backups/team-1,target=/repo" in docker.calls[0][0]


def test_forgetting_names_each_one_and_never_everything():
    docker = Docker()
    run(docker.restic.forget(LOCAL, ["a1", "b2"]))
    assert docker.asked() == ["forget", "a1", "b2"]
    run(docker.restic.forget(LOCAL, []))
    assert len(docker.calls) == 1


def test_a_path_with_a_comma_is_refused():
    """Docker would read the rest of it as options of the mount."""
    with pytest.raises(ValueError):
        Mount("/srv/a,readonly=false", "/source").as_option()


def test_a_run_that_is_given_up_takes_its_container_with_it():
    calls = []

    async def slow(argv, stdin, env):
        calls.append(argv)
        if argv[1] == "run":
            await asyncio.sleep(60)
        return 0, "", ""

    async def give_up():
        work = asyncio.create_task(Restic(DockerEngine(runner=slow)).backup(LOCAL, SOURCE, []))
        await asyncio.sleep(0.01)
        work.cancel()
        with pytest.raises(asyncio.CancelledError):
            await work

    run(give_up())
    name = calls[0][calls[0].index("--name") + 1]
    assert calls[1] == ["docker", "rm", "--force", name]


def test_the_size_of_a_source():
    docker = Docker((0, "2\t/source\n", ""))
    assert run(docker.restic.size(SOURCE)) == 2048
    argv = docker.calls[0][0]
    assert argv[argv.index("--entrypoint") + 1] == "du"
    assert argv[argv.index("--network") + 1] == "none"


def test_a_lock_that_was_left_behind_is_taken_away_once():
    docker = Docker((11, "", "locked"), (0, "", ""), (0, json.dumps(SUMMARY), ""))
    assert backup(docker).id == "abc123"
    assert [docker.asked(at)[0] for at in range(3)] == ["backup", "unlock", "backup"]


def test_a_copy_unlocks_both_stores():
    found = json.dumps([{"id": "remote-1"}])
    docker = Docker((11, "", ""), (0, "", ""), (0, "", ""), (0, "", ""), (0, found, ""))
    assert run(docker.restic.copy(LOCAL, REMOTE, "abc123", "backup:b1")) == "remote-1"
    assert {docker.calls[at][1]["RESTIC_REPOSITORY"] for at in (1, 2)} == {"/repo", REMOTE.location}


def test_a_volume_is_emptied_without_the_network():
    docker = Docker()
    run(docker.restic.empty(Mount("shop_data", "/target")))
    argv = docker.calls[0][0]
    assert argv[argv.index("--network") + 1] == "none"
    assert argv[argv.index("--entrypoint") + 1] == "find"
    assert docker.asked() == ["/target", "-mindepth", "1", "-delete"]
