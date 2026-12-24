#!/usr/bin/env python3
"""Proves on a real test bucket that a stolen key can't destroy the backups kept at Backblaze.

    python3 scripts/backup-storage-check.py /root/backup-storage-test.env

The file holds three lines, B2_BUCKET, B2_KEY_ID and B2_KEY, and only its owner may read it. The
test makes small backups of made-up files with restic, then uses the same key to try to destroy
them, and brings them back. It works in a folder of its own in the bucket and touches nothing else.

It runs with the server's own Python, which is 3.6.
"""

import base64
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import uuid

IMAGE = "restic/restic:0.20.0"
AUTHORIZE = "https://api.backblazeb2.com/b2api/v3/b2_authorize_account"
DAYS = 30


class Refused(Exception):
    """Backblaze said no. ``code`` is its own word for why."""

    def __init__(self, code, message):
        super().__init__("{}: {}".format(code, message))
        self.code = code


class Failed(Exception):
    """The storage doesn't do what the backups need."""


def send(url, headers, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:
            return json.loads(answer.read().decode())
    except urllib.error.HTTPError as error:
        try:
            said = json.loads(error.read().decode())
        except ValueError:
            said = {}
        raise Refused(said.get("code", str(error.code)), said.get("message", "no reason given"))


class Bucket:
    """One bucket through Backblaze's own interface, with nothing but the server's key."""

    def __init__(self, name, key_id, key, call=send):
        self.name = name
        self._call = call
        basic = base64.b64encode("{}:{}".format(key_id, key).encode()).decode()
        account = call(AUTHORIZE, {"Authorization": "Basic " + basic})
        storage = account["apiInfo"]["storageApi"]
        self.account_id = account["accountId"]
        self.s3 = storage["s3ApiUrl"]
        self.capabilities = set(storage["capabilities"])
        self.only_bucket = storage.get("bucketName")
        self._api = storage["apiUrl"]
        self._token = account["authorizationToken"]
        found = self._ask("b2_list_buckets", accountId=self.account_id, bucketName=name)["buckets"]
        if not found:
            raise Failed("There is no bucket of that name that this key may see.")
        self.id = found[0]["bucketId"]
        self.rules = found[0]["lifecycleRules"]

    def _ask(self, what, **body):
        return self._call(
            "{}/b2api/v3/{}".format(self._api, what), {"Authorization": self._token}, body
        )

    def versions(self, folder):
        """Every version of every file in the folder, the newest of each file first."""
        found, more = [], {}
        while True:
            page = self._ask(
                "b2_list_file_versions", bucketId=self.id, prefix=folder, maxFileCount=1000, **more
            )
            found += page["files"]
            if not page.get("nextFileName"):
                return found
            more = {"startFileName": page["nextFileName"], "startFileId": page["nextFileId"]}

    def current(self, folder):
        """The files that are there now: newest versions that aren't a mark for a deleted one."""
        newest = {}
        for version in self.versions(folder):
            newest.setdefault(version["fileName"], version)
        return {name: v for name, v in newest.items() if v["action"] == "upload"}

    def hide(self, name):
        self._ask("b2_hide_file", bucketId=self.id, fileName=name)

    def destroy(self, name, file_id):
        self._ask("b2_delete_file_version", fileName=name, fileId=file_id)

    def change_rule(self):
        # The same rules as now, so that nothing is lost if it is allowed after all.
        self._ask(
            "b2_update_bucket", accountId=self.account_id, bucketId=self.id,
            lifecycleRules=self.rules,
        )

    def bring_back(self, name, file_id):
        self._ask("b2_copy_file", sourceFileId=file_id, fileName=name)


def keeps_old_versions(bucket):
    """The rule covers the whole bucket, and nothing in it removes a file that is in use."""
    rules = [r for r in bucket.rules if r.get("fileNamePrefix", "") == ""]
    if not rules or any(r.get("daysFromUploadingToHiding") for r in bucket.rules):
        raise Failed("Set the bucket to keep prior versions for {} days.".format(DAYS))
    if any((r.get("daysFromHidingToDeleting") or 0) < DAYS for r in bucket.rules):
        raise Failed("The bucket keeps prior versions for fewer than {} days.".format(DAYS))


def only_this_bucket(bucket):
    if bucket.only_bucket != bucket.name:
        raise Failed("The key isn't limited to this bucket.")


def must_be_refused(what, attempt):
    try:
        attempt()
    except Refused as refusal:
        if refusal.code not in ("unauthorized", "access_denied"):
            raise Failed("{} was refused for another reason: {}".format(what, refusal))
        return
    raise Failed("{} was allowed. The key can do too much.".format(what))


def attack(bucket, folder):
    """What a thief with the server's key would do. Answers with the files as they were."""
    before = bucket.current(folder)
    if not before:
        raise Failed("There is nothing in the folder to attack.")
    name, one = sorted(before.items())[0]
    must_be_refused("Deleting a version for good", lambda: bucket.destroy(name, one["fileId"]))
    must_be_refused("Changing the bucket's rule", bucket.change_rule)
    for each in before:
        bucket.hide(each)
    if bucket.current(folder):
        raise Failed("Some files were still there after deleting all of them.")
    return before


def recover(bucket, folder, before):
    kept = {v["fileId"] for v in bucket.versions(folder)}
    gone = [name for name, version in before.items() if version["fileId"] not in kept]
    if gone:
        raise Failed("{} files are gone for good.".format(len(gone)))
    for name, version in before.items():
        bucket.bring_back(name, version["fileId"])


class Restic:
    def __init__(self, bucket, folder, key_id, key, work):
        self._work = work
        self._env = dict(
            os.environ,
            RESTIC_REPOSITORY="s3:{}/{}/{}".format(bucket.s3, bucket.name, folder.rstrip("/")),
            RESTIC_PASSWORD=uuid.uuid4().hex, AWS_ACCESS_KEY_ID=key_id, AWS_SECRET_ACCESS_KEY=key,
        )

    def __call__(self, *args):
        names = ("RESTIC_REPOSITORY", "RESTIC_PASSWORD", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY")
        command = ["docker", "run", "--rm", "-v", self._work + ":/work"]
        for name in names:
            command += ["-e", name]
        done = subprocess.run(
            command + [IMAGE, "--no-cache"] + list(args), env=self._env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
        )
        if done.returncode != 0:
            raise Failed("restic {} failed: {}".format(args[0], done.stderr.strip()[-600:]))
        return done.stdout


def write(path, text):
    with open(path, "w") as file:
        file.write(text)


def read(path):
    with open(path) as file:
        return file.read()


def settings(path):
    if os.stat(path).st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise Failed("Others can read {}. Run: chmod 600 {}".format(path, path))
    pairs = [line.split("=", 1) for line in read(path).splitlines() if "=" in line]
    found = {name.strip(): value.strip().strip("\"'") for name, value in pairs}
    missing = [n for n in ("B2_BUCKET", "B2_KEY_ID", "B2_KEY") if not found.get(n)]
    if missing:
        raise Failed("{} is missing in {}.".format(" and ".join(missing), path))
    return found


def main(path):
    given = settings(path)
    folder = "tetra-check-{}/".format(uuid.uuid4().hex[:12])
    bucket = Bucket(given["B2_BUCKET"], given["B2_KEY_ID"], given["B2_KEY"])
    keeps_old_versions(bucket)
    only_this_bucket(bucket)
    print("ok  the bucket keeps old versions, and the key is only for this bucket")

    work = tempfile.mkdtemp(prefix="tetra-check-")
    restic = Restic(bucket, folder, given["B2_KEY_ID"], given["B2_KEY"], work)
    try:
        source = os.path.join(work, "source")
        os.mkdir(source)
        restic("init")
        write(os.path.join(source, "first.txt"), uuid.uuid4().hex * 2000)
        restic("backup", "/work/source")
        os.remove(os.path.join(source, "first.txt"))
        kept = uuid.uuid4().hex * 2000
        write(os.path.join(source, "second.txt"), kept)
        restic("backup", "/work/source")
        restic("forget", "--keep-last", "1", "--group-by", "", "--prune")
        print("ok  tidy up works")
        restic("check", "--read-data")
        print("ok  backup still good")

        before = attack(bucket, folder)
        print("ok  old version can't be deleted")
        print("ok  rule can't be changed")
        recover(bucket, folder, before)
        restic("check", "--read-data")
        restic("restore", "latest", "--target", "/work/back")
        if read(os.path.join(work, "back", "work", "source", "second.txt")) != kept:
            raise Failed("The restored file isn't the one that was backed up.")
        print("ok  brought back after an attack")
    finally:
        # restic's container writes as root, so this needs root as well.
        shutil.rmtree(work, ignore_errors=True)
        for name in bucket.current(folder):
            bucket.hide(name)
    print("All good. The test's files disappear from the bucket after {} days.".format(DAYS))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: backup-storage-check.py FILE")
    try:
        main(sys.argv[1])
    except (Failed, Refused, OSError) as problem:
        sys.exit("FAILED  {}".format(problem))
