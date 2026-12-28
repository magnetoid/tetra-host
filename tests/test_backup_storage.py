"""The storage elsewhere: whether a stolen key could destroy what is there, and the recovery key."""

import re
from datetime import timedelta

import httpx
import pytest
from backup_helpers import a_team, all_backups, ready, run

from app.db import session_scope
from app.models.backup import Backup, BackupStorage
from app.modules.backups.setup import (
    check_storage,
    confirm_recovery_key,
    connect_storage,
    new_recovery_key,
)
from app.modules.backups.stores import BackupsNotReady, ones_turn, stores_of
from app.services.backblaze import Backblaze
from app.services.http import ProviderAPIError
from app.times import utc_now

GOOD = ["listBuckets", "listFiles", "readFiles", "writeFiles"]
KEPT = [{"fileNamePrefix": "", "daysFromHidingToDeleting": 30, "daysFromUploadingToHiding": None}]


def backblaze(*, rights=GOOD, only="backups", rules=KEPT, status=200, buckets=True):
    def answer(request):
        if status != 200:
            return httpx.Response(status, json={"code": "bad_auth_token"})
        if request.url.path.endswith("b2_authorize_account"):
            return httpx.Response(200, json={
                "accountId": "acc", "authorizationToken": "token", "apiInfo": {"storageApi": {
                    "apiUrl": "https://api.test", "s3ApiUrl": "https://s3.eu.test",
                    "capabilities": rights, "bucketName": only,
                }},
            })
        found = [{"bucketId": "1", "bucketName": "backups", "lifecycleRules": rules}]
        return httpx.Response(200, json={"buckets": found if buckets else []})

    return Backblaze(httpx.AsyncClient(transport=httpx.MockTransport(answer)))


def connect(provider, bucket="backups"):
    async def work():
        async with session_scope() as session:
            storage = await connect_storage(
                session, provider, bucket=bucket, key_id="id", secret="very-secret"
            )
        return storage

    return run(work)


@pytest.mark.parametrize("rules", [KEPT, []])
def test_a_storage_that_keeps_what_is_deleted_is_protected(rules):
    storage = connect(backblaze(rules=rules))
    assert (storage.protected, storage.problem, storage.endpoint) == (True, "", "https://s3.eu.test")
    assert "very-secret" not in storage.secret and storage.checked_at


@pytest.mark.parametrize("change,said", [
    ({"rights": [*GOOD, "deleteFiles"]}, "This key can delete old versions. Make one without the right to delete."),
    ({"rights": [*GOOD, "writeBuckets"]}, "change the bucket's rule"),
    ({"rights": [*GOOD, "deleteBuckets"]}, "delete buckets"),
    ({"rights": [*GOOD, "writeKeys"]}, "make other keys"),
    ({"rights": [*GOOD, "writeBucketRetentions"]}, "how long files are locked"),
    ({"only": None}, "isn't limited to this bucket"),
    ({"rules": [{**KEPT[0], "daysFromHidingToDeleting": 7}]}, "keep prior versions for 30 days"),
])
def test_each_way_to_destroy_backups_is_named(change, said):
    storage = connect(backblaze(**change))
    assert not storage.protected and said in storage.problem


@pytest.mark.parametrize("change,said", [
    ({"rights": ["listBuckets", "readFiles"]}, "can't read and write"),
    ({"rules": [{**KEPT[0], "daysFromUploadingToHiding": 5}]}, "hides files by itself"),
    ({"status": 401}, "doesn't accept this key"),
])
def test_a_storage_that_cant_be_used_isnt_connected(change, said):
    async def work():
        async with session_scope() as session:
            with pytest.raises(BackupsNotReady, match=said):
                await connect_storage(
                    session, backblaze(**change), bucket="backups", key_id="id", secret="s"
                )
        async with session_scope() as session:
            return await session.get(BackupStorage, 1)

    assert run(work) is None


def test_a_bucket_that_isnt_there_is_said_in_words():
    with pytest.raises(ProviderAPIError, match="no bucket of that name"):
        connect(backblaze(buckets=False))


def test_a_storage_that_lost_its_protection_goes_on_and_says_so():
    async def work():
        await ready()
        async with session_scope() as session:
            storage = await check_storage(session, backblaze(only="b", rights=[*GOOD, "deleteFiles"]))
        return storage, (await stores_of((await a_team())[0])).away

    storage, away = run(work)
    assert not storage.protected and "delete old versions" in storage.problem and away is not None


def test_a_storage_that_doesnt_answer_isnt_called_unprotected():
    async def work():
        await ready()
        async with session_scope() as session:
            return await check_storage(session, backblaze(status=400))

    storage = run(work)
    assert storage.protected and "didn't answer" in storage.problem


def test_another_bucket_gets_everything_that_is_still_here():
    async def work():
        await ready()
        async with session_scope() as session:
            session.add(Backup(
                tenant_id="t", environment_id="e", stack="shop", item="i", kind="files",
                status="ok", here_id="one", away_id="two", away_status="ok",
            ))
        async with session_scope() as session:
            await connect_storage(session, backblaze(), bucket="backups", key_id="id", secret="s")
        return (await all_backups())[0]

    backup = run(work)
    assert (backup.here_id, backup.away_id, backup.away_status) == ("one", "", "error")
    assert backup.away_tried_at is not None


def test_the_recovery_key_opens_the_panels_store_and_can_be_typed_in_any_way():
    async def work():
        async with session_scope() as session:
            first = await new_recovery_key(session)
            key = await new_recovery_key(session)
        async with session_scope() as session:
            said = [await confirm_recovery_key(session, typed) for typed in (first, "", "nonsense")]
        async with session_scope() as session:
            unconfirmed = (await session.get(BackupStorage, 1)).recovery_confirmed_at
            said.append(await confirm_recovery_key(session, f" {key.lower().replace('-', '  ')} "))
        return key, said, unconfirmed, (await stores_of("")).here.password

    key, said, unconfirmed, password = run(work)
    assert re.fullmatch(r"([A-HJ-NP-Z2-9]{4}-){7}[A-HJ-NP-Z2-9]{4}", key)
    assert said == [False, False, False, True] and unconfirmed is None
    assert password == key


def test_a_confirmed_key_is_never_replaced():
    async def work():
        async with session_scope() as session:
            await confirm_recovery_key(session, await new_recovery_key(session))
            with pytest.raises(BackupsNotReady, match="There is a recovery key already"):
                await new_recovery_key(session)

    run(work)


def test_a_bucket_that_is_gone_is_no_longer_called_protected():
    async def work():
        await ready()
        async with session_scope() as session:
            return await check_storage(session, backblaze(buckets=False))

    storage = run(work)
    assert not storage.protected and "no bucket of that name" in storage.problem


def test_a_long_silence_isnt_called_protected():
    async def work():
        await ready()
        seen = []
        for days in (1, 8):
            async with session_scope() as session:
                storage = await session.get(BackupStorage, 1)
                storage.checked_at = at = utc_now() - timedelta(days=days)
                await check_storage(session, backblaze(status=400))
                seen.append((storage.protected, storage.checked_at == at))
        return seen

    assert run(work) == [(True, True), (False, True)], "the last time it answered stays"


def test_leaving_a_bucket_with_the_only_copies_must_be_meant():
    async def work():
        await ready()
        async with session_scope() as session:
            session.add(Backup(
                tenant_id="t", environment_id="e", stack="shop", item="i", kind="files",
                status="ok", away_id="two", away_status="ok",
            ))
        new = {"bucket": "backups", "key_id": "id", "secret": "s"}
        with pytest.raises(BackupsNotReady, match="1 backup is only in b"):
            async with session_scope() as session:
                await connect_storage(session, backblaze(), **new)
        kept = (await all_backups())[0].away_id
        async with session_scope() as session:
            await connect_storage(session, backblaze(), **new, leave_old=True)
        return kept, (await all_backups())[0].away_id

    assert run(work) == ("two", "")


def test_the_bucket_isnt_changed_while_a_copy_goes_to_the_old_one(monkeypatch):
    """The copy would be written down as if it were in the new one."""
    monkeypatch.setattr("app.modules.backups.stores._A_MOMENT", 0.01)

    async def change_to(endpoint):
        async with session_scope() as session:
            (await session.get(BackupStorage, 1)).endpoint = endpoint
        async with session_scope() as session:
            storage = await connect_storage(session, backblaze(), bucket="backups", key_id="id", secret="s")
            # The next backup may start now, so it must find the new one already.
            async with session_scope() as other:
                return storage.bucket == (await other.get(BackupStorage, 1)).bucket

    async def work():
        await ready()
        async with ones_turn():
            with pytest.raises(BackupsNotReady, match="Change the storage when that is done"):
                await change_to("https://s3.test")
            async with session_scope() as session:
                kept = (await session.get(BackupStorage, 1)).bucket
        saved = await change_to("https://s3.test")
        async with ones_turn():  # Another key of the same bucket harms nothing.
            await change_to("https://s3.eu.test")
        return kept, saved

    assert run(work) == ("b", True)
