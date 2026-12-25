"""The storage test itself: it must fail when the storage doesn't protect the backups."""

import importlib.util
import os
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "backup-storage-check.py"
spec = importlib.util.spec_from_file_location("backup_storage_check", SCRIPT)
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)

SAFE = {"listBuckets", "listFiles", "readFiles", "writeFiles"}
KEEP_30 = [{"fileNamePrefix": "", "daysFromUploadingToHiding": None, "daysFromHidingToDeleting": 30}]


class PretendBackblaze:
    def __init__(self, capabilities=SAFE, rules=KEEP_30, only_bucket="test"):
        self.capabilities, self.rules, self.only_bucket = set(capabilities), rules, only_bucket
        self.versions = []  # the oldest first
        self.forgets = False
        self.next_id = 0

    def add(self, name, action="upload"):
        self.next_id += 1
        self.versions.append({"fileName": name, "fileId": f"id{self.next_id}", "action": action})

    def __call__(self, url, headers, body=None):
        what = url.rsplit("/", 1)[1]
        if what == "b2_authorize_account":
            return {
                "accountId": "a", "authorizationToken": "t",
                "apiInfo": {"storageApi": {
                    "apiUrl": "https://api.test", "s3ApiUrl": "https://s3.test",
                    "capabilities": sorted(self.capabilities), "bucketName": self.only_bucket,
                }},
            }
        needs = {
            "b2_list_buckets": "listBuckets", "b2_list_file_versions": "listFiles",
            "b2_hide_file": "writeFiles", "b2_copy_file": "writeFiles",
            "b2_delete_file_version": "deleteFiles", "b2_update_bucket": "writeBuckets",
        }[what]
        if needs not in self.capabilities:
            raise check.Refused("unauthorized", "no")
        return getattr(self, what)(body) or {}

    def b2_list_buckets(self, body):
        return {"buckets": [{"bucketId": "b", "lifecycleRules": self.rules}]}

    def b2_list_file_versions(self, body):
        names = sorted({v["fileName"] for v in self.versions if v["fileName"].startswith(body["prefix"])})
        ordered = [v for n in names for v in reversed(self.versions) if v["fileName"] == n]
        # Two at a time, as a real bucket answers in pages too.
        start = next((i for i, v in enumerate(ordered) if v["fileId"] == body.get("startFileId")), 0)
        rest = ordered[start + 2:]
        return {
            "files": ordered[start:start + 2],
            "nextFileName": rest[0]["fileName"] if rest else None,
            "nextFileId": rest[0]["fileId"] if rest else None,
        }

    def b2_hide_file(self, body):
        if self.forgets:
            self.versions = [v for v in self.versions if v["fileName"] != body["fileName"]]
        self.add(body["fileName"], "hide")

    def b2_copy_file(self, body):
        assert any(v["fileId"] == body["sourceFileId"] for v in self.versions)
        self.add(body["fileName"])

    def b2_delete_file_version(self, body):
        self.versions = [v for v in self.versions if v["fileId"] != body["fileId"]]

    def b2_update_bucket(self, body):
        self.rules = body["lifecycleRules"]


def bucket_of(there):
    for name in ("f/a", "f/b", "f/c", "other/d"):
        there.add(name)
    return check.Bucket("test", "id", "key", call=there)


def test_a_thief_can_hide_the_backups_but_they_come_back():
    there = PretendBackblaze()
    bucket = bucket_of(there)
    before = check.attack(bucket, "f/")
    assert sorted(before) == ["f/a", "f/b", "f/c"]
    assert bucket.current("f/") == {}
    check.recover(bucket, "f/", before)
    assert sorted(bucket.current("f/")) == ["f/a", "f/b", "f/c"]
    assert sorted(bucket.current("other/")) == ["other/d"]


@pytest.mark.parametrize(
    ("extra", "says"),
    [("deleteFiles", "Deleting a version for good"), ("writeBuckets", "Changing the bucket's rule")],
)
def test_a_key_that_can_do_too_much_fails(extra, says):
    with pytest.raises(check.Failed, match=f"{says} was allowed"):
        check.attack(bucket_of(PretendBackblaze(SAFE | {extra})), "f/")


def test_a_storage_that_forgets_fails():
    there = PretendBackblaze()
    bucket = bucket_of(there)
    there.forgets = True
    before = check.attack(bucket, "f/")
    with pytest.raises(check.Failed, match="3 files are gone for good"):
        check.recover(bucket, "f/", before)


@pytest.mark.parametrize(
    "rules",
    [
        [],
        [{"fileNamePrefix": "", "daysFromUploadingToHiding": None, "daysFromHidingToDeleting": 1}],
        [{"fileNamePrefix": "", "daysFromUploadingToHiding": 5, "daysFromHidingToDeleting": 30}],
        [{"fileNamePrefix": "logs/", "daysFromUploadingToHiding": None, "daysFromHidingToDeleting": 30}],
    ],
)
def test_a_bucket_that_doesnt_keep_old_versions_fails(rules):
    with pytest.raises(check.Failed, match="prior versions"):
        check.keeps_old_versions(bucket_of(PretendBackblaze(rules=rules)))


def test_the_right_rule_passes_and_a_key_for_all_buckets_fails():
    check.keeps_old_versions(bucket_of(PretendBackblaze()))
    with pytest.raises(check.Failed, match="limited"):
        check.only_this_bucket(bucket_of(PretendBackblaze(only_bucket=None)))


def test_a_key_that_others_can_read_is_refused(tmp_path):
    file = tmp_path / "key.env"
    file.write_text("B2_BUCKET=test\nB2_KEY_ID=id\nB2_KEY=a=b\n")
    os.chmod(file, 0o644)
    with pytest.raises(check.Failed, match="chmod 600"):
        check.settings(str(file))
    os.chmod(file, 0o600)
    assert check.settings(str(file)) == {"B2_BUCKET": "test", "B2_KEY_ID": "id", "B2_KEY": "a=b"}
    file.write_text("B2_BUCKET=test\n")
    with pytest.raises(check.Failed, match="B2_KEY_ID and B2_KEY"):
        check.settings(str(file))
