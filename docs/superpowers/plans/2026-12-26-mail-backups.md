# Backups of mail: implementation plan, step 1

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The whole mail server is backed up every six hours, here and off the server, and a mailbox's mail can be brought back into a new folder from the panel.

**Architecture:** Mail is one more kind in the queue of `app/modules/backups` (`MAIL`), with a store of its own, made the way the panel's own backup is: one restic run over several mounts. Bringing back takes one mailbox's files out of a backup into a folder beside the live mail, and Dovecot imports them. A table written with each backup says which mailboxes it holds and whose they were.

**Tech stack:** FastAPI, async SQLAlchemy, Alembic, restic 0.20 in Docker, Dovecot's `doveadm`; Next.js 16, React 19, Vitest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-26-mail-and-database-backups-design.md`, the parts "Mail" and step 1 of "Order of building". Databases, the weekly proof and the lost server get plans of their own.

## Global constraints

- **Nothing here touches live mail.** The trial and the real test run on GitHub's machines, on a Mailcow that is thrown away. A first try on the live server needs the owner's yes at that time, on a mailbox made for it.
- Only `app/modules/backups/mail.py` and `mailboxes.py` know how Mailcow is laid out.
- Live mail is mounted **read only** for a backup. For bringing back, the container sees one new subfolder and nothing else (`volume-subpath`, Docker 26 or newer).
- `Restic.restore` runs with `--delete`. It must never be given a mail volume.
- What goes into a shell script in Dovecot's container is checked first and quoted with `shlex.quote`.
- Nothing is overwritten and nothing is deleted in a mailbox, also after a failure halfway.
- A backup of one team's mail is never offered to another team, also when the domain changed hands.
- Times: every 6 hours (00, 06, 12, 18 UTC) or every 24 (00 UTC). Kept 3 days here, 30 off the server. 20 GB stay free.
- New columns and tables only in Alembic (`0027`). Every new `/api/v1` route is sorted in `tests/test_plugin_guards.py` and in the OpenAPI snapshot.
- Interface text: plain words, sentence case, no em dashes, "account" or "team" and never "tenant". Unknown is never shown as zero.
- Tests use no provider and no Docker, apart from the job in Task 1 and Task 9.
- Commits end with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.

## Decided here, which the spec left open

- **The folder of Mailcow itself is copied whole** (about 100 MB, its `.git` included), not only `mailcow.conf` and `data/conf`. That also says exactly which version it was, and needs no file mounted alone.
- **The panel is backed up right after mail gets its store**, so that the key of the new store is off the server too, and not only the next night.
- **Quota is compared in Mailcow's own numbers** (`quota2`), noted with the backup, not by the size of files on the disk, which are packed.
- **After a failure halfway the new folder stays**, with a sentence that says so. Deleting from a mailbox would break the rule above.
- Calendars and contacts are in the backup, but come back only with the whole server. The screen says so.

## Review focus

1. A domain that now belongs to another team: its new owner sees and gets nothing from before. (Task 6)
2. An address such as `o'neil+x@shop.example`, or one with a space or `$(…)`: quoted or refused, never run. (Task 6)
3. The panel stops during an import: nothing of the live mail is touched, the files beside it go, and the person reads what happened. (Task 6)
4. Mailcow is restarting when its backup is due: that backup fails with a reason, others go on, and the next slot tries again. (Task 5)
5. The same backup is brought back twice: two folders, no message twice in one folder. (Task 6)

## Files

| File | What it does |
|---|---|
| `scripts/ci/mailcow.sh` (new) | Puts up a throwaway Mailcow on a CI machine |
| `.github/workflows/mail.yml` (new) | Runs the trial and the real test when their files change |
| `tests/test_real_mail.py` (new) | The trial, and later the real test |
| `app/services/docker_engine.py` | `Mount.folder`, finding a stack by a service, its volumes by Compose's names |
| `app/services/restic.py` | Copying what moves, and taking one folder out |
| `app/models/backup.py`, `alembic/versions/0027_mail_backups.py` (new) | `MAIL`, `BackupMailbox`, `MailboxRestore`, `mail_every_hours` |
| `app/modules/backups/mail.py` (new) | Where Mailcow is and what of it is copied |
| `app/modules/backups/runner.py`, `nightly.py`, `service.py` | Queue, times, second pass, keeping and dropping |
| `app/modules/backups/mailboxes.py` (new) | Bringing back one mailbox |
| `app/modules/mail/backups_api.py` (new), `app/modules/backups/routes.py` | Endpoints for teams, and for platform admins |
| `apps/console/src/plugins/mail/mailbox-backups.tsx`, `deleted-mailboxes.tsx`, `apps/console/src/plugins/backups/mail-backup.tsx` (new) | The screens |
| `tetra_cli/cli.py`, `client.py` | `tetra mail backups`, `tetra mail restore`, `tetra backup mail` |
| `docs/OPERATIONS.md`, `CLAUDE.md`, ADR 0027 | How it works and why |

---

### Task 1: The trial in a throwaway Mailcow

It answers what the rest is built on. It uses `docker`, `restic` and `doveadm` directly and none of the panel's code. **Tasks 2 to 9 start only when it passes.** The branch has to be pushed for it, because this needs Docker, which only GitHub's machines have.

**Files:** create `scripts/ci/mailcow.sh`, `.github/workflows/mail.yml`, `tests/test_real_mail.py`.

**Produces:** a folder `/opt/mailcow-trial`, Compose project `mailcowtrial`, an API key in `$MAILCOW_API_KEY`; and the findings, written at the end of this plan.

- [ ] **Step 1: `scripts/ci/mailcow.sh`.** Clone `mailcow/mailcow-dockerized` at the tag in `MAILCOW_REF`, run its `generate_config.sh` without questions (`MAILCOW_HOSTNAME=mail.trial.test`, `MAILCOW_TZ=UTC`), then set `COMPOSE_PROJECT_NAME=mailcowtrial`, `SKIP_LETS_ENCRYPT=y`, `SKIP_CLAMD=y`, `SKIP_FTS=n`, `SKIP_UNBOUND_HEALTHCHECK=y`, a random `API_KEY`, and `API_ALLOW_FROM`. Start it and wait, at most 10 minutes, until the API lists domains. It refuses to run unless `CI=true`.
- [ ] **Step 2: `mail.yml`.** Runs on a push to any branch and on a pull request, with `paths:` of the files in the table above that are about mail, `restic.py` and `docker_engine.py`. A matrix of two versions: `2026-05c` and the newest release. `TETRA_REAL_MAILCOW=1`, a limit of 40 minutes.
- [ ] **Step 3: `tests/test_real_mail.py`**, skipped without `TETRA_REAL_MAILCOW=1`. Through the API it makes `shop.test` with `ana` and `bob`. Then:

| Test | What must be true |
|---|---|
| `test_mail_is_encrypted_on_the_disk` | A message saved with `doveadm save` can't be read in its file. One put into `cur` unencrypted can |
| `test_a_running_mail_server_is_copied_whole` | While a loop saves messages, moves them between folders and changes their flags, restic copies the volumes read only. Written down: exit code, and the exact `error` lines on stderr for a file that went away |
| `test_the_import_opens_encrypted_messages` | 200 messages in `INBOX`, `Sent` and `Work/2026`, one with an attachment of 5 MB, some unencrypted. Ana loses all of them. Her folder from the backup is put into `_restored/x` through `volume-subpath`, and imported into `Restored 20 Dec`. The hash of every message is as before, also for the unencrypted ones, and the folders are below it by their names |
| `test_the_import_leaves_the_mailbox_alone` | What Ana has now keeps its UIDs and flags. Bob has nothing new |
| `test_a_full_mailbox_is_refused_by_the_import` | With a quota of 1 MB the import ends with an error. Written down: which one, and what is in the new folder |
| `test_the_accounts_come_with_it` | The dump made with the script of `found_database("mariadb:10.11", …)` loads into an empty MariaDB, and has both mailboxes. After Redis' `SAVE` its `dump.rdb` in the backup holds `DKIM_PRIV_KEYS` |

  The commands to try: `doveadm import -u ana@shop.test -s maildir:/var/vmail/_restored/x:INDEX=MEMORY "Restored 20 Dec" all`, and without `:INDEX=MEMORY` if Dovecot doesn't take it.
- [ ] **Step 4: Push the branch, read the run, and write the findings** at the end of this plan: each command as it worked, each number, each exact text of an error. If the import can't open the messages, stop: the spec's other way (over IMAP) then replaces Task 6, and the owner hears of it first.
- [ ] **Step 5: Commit** `test(mail): what a throwaway Mailcow says about copying and importing`.

---

### Task 2: restic and Docker learn what mail needs

**Files:** modify `app/services/docker_engine.py`, `app/services/restic.py`; test `tests/test_restic.py`, `tests/test_docker_engine.py`.

**Produces:**
- `Mount(source, target, read_only=False, folder="")`: `folder` is a subfolder of a volume, as `volume-subpath`. `ValueError` with a server's folder, a comma, `..` or a leading `/`.
- `DockerEngine.stacks_with(service: str) -> dict[str, str]`: each Compose project that has a container of this service, and the folder it was started from (labels `com.docker.compose.project` and `.project.working_dir`).
- `DockerEngine.volumes_of(project: str) -> dict[str, str]`: Compose's name of each volume (label `com.docker.compose.volume`) to Docker's.
- `DockerEngine.exec_output(project: str, service: str, script: str) -> str`, which raises `DockerEngineError` unless the script ends well.
- `ResticError` also has `out` and `err`. `Snapshot` also has `missed: int = 0`.
- `Restic.backup(…, moving: bool = False)` and `Restic.size(source, *, moving: bool = False)`.
- `Restic.take_out(repo: Repo, snapshot: str, folder: str, target: Mount) -> None`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_a_subfolder_of_a_volume_is_mounted_alone():
    assert Mount("mail", "/target", folder="_restored/x").as_option() == (
        "type=volume,source=mail,target=/target,volume-subpath=_restored/x"
    )

@pytest.mark.parametrize("folder", ["../x", "/x", "a/../../x", "a,b"])
def test_a_subfolder_never_leads_out(folder): ...          # ValueError

def test_files_that_went_away_are_counted(): ...           # exit 3, two "no such file or directory": missed == 2
def test_a_file_that_cannot_be_read_is_an_error(): ...     # exit 3, "permission denied" among them: ResticError
def test_without_moving_a_missed_file_is_an_error(): ...   # exit 3 as today
def test_the_size_counts_although_a_file_went_away(): ...  # du exits 1 and gives a size
def test_taking_a_folder_out_deletes_nothing():
    # argv has "restore", "abc:/source/vmail/shop.test/ana/Maildir", "--target", "/target", and no "--delete"
def test_taking_out_needs_a_subfolder_of_the_volume(): ... # ValueError for a target without folder=
```

- [ ] **Step 2: Run** `pytest tests/test_restic.py tests/test_docker_engine.py`. Expected: the new ones fail, the old ones pass.
- [ ] **Step 3: Implement.** A missed file is an `error` line on stderr whose message says that it isn't there, in the words Task 1 found. Any other error raises. `out` and `err` go through the same hiding of passwords as the message.
- [ ] **Step 4: Run again.** Expected: all pass. **Commit** `feat(backups): restic copies what moves, and takes one folder out`.

---

### Task 3: What is written down

**Files:** modify `app/models/backup.py`, `app/models/__init__.py`; create `alembic/versions/0027_mail_backups.py`; test `tests/test_backup_models.py`.

**Produces:**
- `MAIL = "mail"`: the kind, the stack, the item and the store of mail backups. Teams' ids are UUIDs, so it is nobody's.
- `BackupStorage.mail_every_hours: int`, 6 at first.
- `BackupMailbox`, table `backup_mailboxes`: `backup_id` and `address` (primary key together), `domain`, `tenant_id` (the team it belonged to then, `""` for none), `messages`, `bytes`, `quota_bytes`. Indexes on `address` and `domain`.
- `MailboxRestore`, table `mailbox_restores`: `id`, `backup_id`, `tenant_id`, `address`, `folder`, `status` (`WAITING`, `RUNNING`, `OK`, `ERROR`), `error` (500), `messages` (None until known), `created_at`, `finished_at`.

- [ ] **Step 1: Failing tests:** `test_the_migration_adds_mail_backups` (from `0026` up, down and up again, with a storage row in it that then says 6), and `test_a_new_database_has_the_same_tables` as the file does for its other tables.
- [ ] **Step 2: Run** `pytest tests/test_backup_models.py`. Expected: fail. **Step 3: Implement**, with the checks for what `create_all` made already, as in `0023` and `0026`. **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `feat(backups): tables for backups of mail`.

---

### Task 4: Where Mailcow is, and what of it is copied

**Files:** create `app/modules/backups/mail.py`; test `tests/test_mail_backup_parts.py`.

**Consumes:** Task 2's `stacks_with`, `volumes_of`, `exec_output`, `Mount`; `found_database` from `app/services/app_databases.py`.

**Produces:**

```python
DOVECOT, MYSQL_SERVICE, REDIS = "dovecot-mailcow", "mysql-mailcow", "redis-mailcow"
VOLUMES = {"vmail": "vmail-vol-1", "crypt": "crypt-vol-1", "redis": "redis-vol-1",
           "rspamd": "rspamd-vol-1", "postfix": "postfix-vol-1"}

@dataclass(frozen=True, slots=True)
class MailServer:
    stack: str
    folder: str                 # where Mailcow was installed
    volumes: dict[str, str]     # "vmail" -> Docker's name

@dataclass(frozen=True, slots=True)
class HeldMailbox:
    address: str
    messages: int
    bytes: int
    quota_bytes: int

async def find(engine: DockerEngine) -> MailServer | None
async def copy_into(folder: Path, engine: DockerEngine, server: MailServer) -> None
def folders_inside(server: MailServer, source: str) -> list[Mount]
async def mailboxes(engine: DockerEngine, server: MailServer) -> list[HeldMailbox]
```

- [ ] **Step 1: Failing tests**, with a pretend Docker like that of `backup_helpers.World`:

| Test | Asserts |
|---|---|
| `test_it_is_found_by_its_labels` | A project called `post` with `dovecot-mailcow` is found, with its folder and five volumes |
| `test_no_mailcow_is_no_problem` | `None` |
| `test_two_are_refused` | `BackupsNotReady("There is more than one Mailcow on this server, so none is backed up.")` |
| `test_one_without_its_volumes_is_refused` | `BackupsNotReady` that names what is missing, such as `crypt` |
| `test_what_is_copied` | The work folder has `dump.sql` and empty `vmail`, `crypt`, `redis`, `rspamd`, `postfix`, `mailcow`. `folders_inside` mounts six, all read only |
| `test_redis_saves_before_the_copy` | `SAVE` is asked before `copy_into` returns, with the password from the container's environment and not in the arguments |
| `test_who_is_in_it` | Two lines of the database become two `HeldMailbox`. An empty answer is an empty list |

- [ ] **Step 2: Run** `pytest tests/test_mail_backup_parts.py`. Expected: fail to import.
- [ ] **Step 3: Implement.** The dump is `found_database("mariadb", {}, []).dump_script` through `exec_to_file`. The mailboxes come from the same database, with its password from the container's environment:

```sql
SELECT m.username, COALESCE(q.messages, 0), COALESCE(q.bytes, 0), m.quota
FROM mailbox m LEFT JOIN quota2 q ON q.username = m.username WHERE m.kind = ''
```

  (`kind` is empty for people's mailboxes, and names rooms and things otherwise.)
- [ ] **Step 4: Run.** Expected: pass. **Commit** `feat(backups): what a mail server is made of`.

---

### Task 5: Mail in the queue

**Files:** modify `app/modules/backups/runner.py`, `nightly.py`, `service.py`; test `tests/test_mail_backup.py`, and extend `tests/backup_helpers.py` with a mail server and `missed`.

**Consumes:** Tasks 2 to 4.

**Produces:**
- `BackupRunner.enqueue_mail(trigger: str) -> Backup`, `BackupRunner.run_due_mail(now: datetime) -> bool`.
- `last_mail_time(every_hours: int, now: datetime) -> datetime`.
- `service.of_the_mail(session) -> list[Backup]` (the newest 10), `service.set_mail_hours(session, hours: int) -> BackupStorage`.

- [ ] **Step 1: Failing tests:**

| Test | Asserts |
|---|---|
| `test_mail_is_backed_up_every_six_hours` | At 12:00, 12:01, 18:00: `True, False, True`. With 24 hours: once a day, at 00:00 |
| `test_a_time_that_passed_while_the_panel_was_off_counts_once` | Started at 17:10: one backup, and the next at 18:00 |
| `test_it_goes_on_with_the_plugin_off` | As `test_it_runs_each_night_even_with_the_plugin_off` of the panel |
| `test_it_waits_for_the_recovery_key` | `BackupsNotReady`, and nothing is due |
| `test_the_panel_follows_when_mail_gets_its_store` | The first `enqueue_mail` makes the store, then queues the panel and the mail, the panel first. The second queues mail alone |
| `test_who_was_in_it_is_written_down_with_their_team` | Rows for Ana with her team's id, and for a domain of no team with `""` |
| `test_what_was_missed_is_copied_again_at_once` | `missed=3`, then `0`: two runs, the first snapshot is forgotten, and there is no note |
| `test_what_is_missed_twice_is_said` | The note is `4 messages were being moved. They are in the next backup.`, for one `1 message was being moved. It is in the next backup.`, and it counts as good |
| `test_mailcow_that_does_not_answer_fails_with_a_reason` | `error`, with words. The app's backup behind it is made. The next is due at the next slot |
| `test_without_mailcow_nothing_is_queued` | `run_due_mail` is `False`, and Docker isn't asked again in the same slot |
| `test_the_newest_stays_and_old_ones_go_with_their_list` | `drop_old` after 40 days leaves one, and no rows of `backup_mailboxes` for those that are gone |
| `test_teams_do_not_see_it` | `all_teams` has no row for it. `Restores.accept` answers `BackupNotFound` |

- [ ] **Step 2: Run** `pytest tests/test_mail_backup.py`. Expected: fail.
- [ ] **Step 3: Implement.** In `_make` the branches for the panel and for mail share the part from the work folder to `restic.backup`. The rows of `backup_mailboxes` are written once the backup is good. The team comes from `TenantResource` (Mailcow, mail domain). Every place that means "the panel" by an empty team (`drop_old`, `all_teams`) also knows `MAIL`. `nightly.tick` calls `run_due_mail` beside `run_due_panel`.
- [ ] **Step 4: Run** `pytest tests/test_mail_backup.py tests/test_backup_runner.py tests/test_panel_backup.py tests/test_backup_interrupted.py`. Expected: pass. **Commit** `feat(backups): the mail server, every six hours`.

---

### Task 6: Bringing back a mailbox

**Files:** create `app/modules/backups/mailboxes.py`; modify `runner.py` (`_spared` and `drop_old` also spare what a `MailboxRestore` uses), `service.py` (`delete_now` refuses it), `nightly.py` (`_recover`); test `tests/test_mailbox_restore.py`.

**Consumes:** `mail.find`, `Restic.take_out`, `BackupMailbox`, `MailboxRestore`.

**Produces:**

```python
class Mailboxes:
    def __init__(self, runner: BackupRunner | None = None) -> None
    async def holding(self, session, tenant_id: str, address: str, *, everybody: bool) -> list[tuple[Backup, BackupMailbox]]
    async def in_domain(self, session, tenant_id: str, domain: str, *, everybody: bool) -> list[BackupMailbox]  # the newest of each address
    async def accept(self, tenant_id: str, backup_id: str, address: str, room: int | None, *, everybody: bool) -> MailboxRestore
    async def start(self, …same…) -> MailboxRestore       # accept, then run beside the request
    async def run(self, restore_id: str) -> None
    async def recover(self) -> int
```

`everybody` is `TenantResourceFilter.is_platform()`: the platform's own team. `room` is what the mailbox has left in bytes, `None` for no limit.

- [ ] **Step 1: Failing tests:**

| Test | Asserts |
|---|---|
| `test_the_order_of_the_work` | Make the folder (`install -d -o vmail -g vmail -m 700`), ask where the mail is (`doveadm user -f mail`), ask for the folders, take out, import, count, remove the folder |
| `test_only_the_new_folder_is_seen` | The mount of `take_out` has `folder="_restored/<id>"`, and restic is asked for `vmail/shop.example/ana/Maildir` alone |
| `test_the_folder_is_named_by_its_day` | `Restored 20 Dec`, then `Restored 20 Dec 2` when that is there |
| `test_an_address_never_runs_as_a_command` | `o'neil+x@shop.example` and `$(id)@shop.example` arrive quoted, as one word. `a b@shop.example` and `a/../b@shop.example` are refused before Docker is asked |
| `test_a_folder_that_leads_elsewhere_is_refused` | Dovecot answers `maildir:/var/vmail/../etc`: `BackupsNotReady`, and nothing was taken out |
| `test_another_teams_backup_is_not_there` | `BackupNotFound`, also when the domain is this team's now but wasn't then. The platform's own team gets it |
| `test_a_mailbox_that_was_not_in_it` | `BackupsNotReady("This mailbox isn't in that backup.")` |
| `test_no_room_in_the_mailbox` | `BackupsNotReady("There isn't enough room in this mailbox: 1.2 GB more is needed. Make it larger first.")`, and Docker isn't asked |
| `test_no_room_on_the_server` | Twice the size plus 5 GB has to be free |
| `test_one_at_a_time_for_a_mailbox` | A second one is refused while the first waits or runs |
| `test_a_failed_import_says_what_is_there` | `error`: `It stopped halfway. What came back so far is in “Restored 20 Dec”.` The folder beside the mail is removed. No script deletes from a mailbox |
| `test_after_a_restart` | `recover` marks what ran as failed with that sentence, starts again what only waited, and removes `_restored`. When Mailcow is down it still ends well, and the next mail backup removes it first |
| `test_a_backup_in_use_stays` | `drop_old` and `delete_now` leave it |
| `test_it_comes_from_the_storage_when_it_is_gone_here` | `take_out` is asked of the store away |

- [ ] **Step 2: Run** `pytest tests/test_mailbox_restore.py`. Expected: fail to import.
- [ ] **Step 3: Implement.** Addresses must match `_MAILBOX` of the mail service, which moves to `app/services/mailcow.py` as `is_address(text: str) -> bool` for both to use. Ids of restores are UUIDs, the only thing in the name of the folder. Where the mail is comes from Dovecot's answer, `maildir:/var/vmail/<folder>:…`: the format is kept for the import, and the folder must be below `/var/vmail/`.
- [ ] **Step 4: Run** it with `tests/test_backup_restore.py`, `tests/test_mail_backup.py` and `tests/test_mail_writes.py`. Expected: pass. **Commit** `feat(mail): a mailbox's mail comes back into a new folder`.

---

### Task 7: The endpoints

**Files:** create `app/modules/mail/backups_api.py`; modify `app/modules/mail/plugin.py`, `app/modules/mail/api.py`, `app/modules/backups/routes.py`, `tests/test_plugin_guards.py` and the OpenAPI snapshot; test `tests/test_mail_backups_api.py`, `tests/test_backups_api.py`.

**Produces** (dates are ISO, UTC):

| Route | Who | Answer |
|---|---|---|
| `GET /mail/domains/{domain}` | as today | also `last_backup_at`, null when never |
| `GET /mail/domains/{domain}/backups` | the team | `MailBackupsOut{ready, has_storage, last_at, deleted: [{address, last_at}]}` |
| `GET /mail/mailboxes/{address}/backups` | the team | `MailboxBackupsOut{ready, has_storage, last_at, backups: [{id, created_at, messages, bytes, here, away}], restores: [MailboxRestoreOut]}` |
| `POST /mail/mailboxes/{address}/restore` `{backup_id}` | owners and admins | 202 `{restore: MailboxRestoreOut, password}`. `password` only when the mailbox was made again |
| `GET /admin/backups` | platform admins | also `mail: {found, problem, every_hours, backups}` |
| `POST /admin/backups/mail` | platform admins | 202, the backup |
| `PUT /admin/backups/mail` `{every_hours: 6 or 24}` | platform admins | the same `mail` |

`MailboxRestoreOut{id, folder, status, error, messages, backup_at, created_at, finished_at}`.

- [ ] **Step 1: Failing tests:** a member who is no owner or admin gets 403 for the restore and can read the rest; another team gets 404 for each; the mail routes work with the Backups plugin off; a deleted mailbox is made again with the size it had, within the plan, and its password is answered once; when the plan has no room for it, the plan's own words come back and nothing was made; the activity log has `mail.restore` with the address and the time of the backup, and the password is nowhere in it; without Mailcow `found` is false; `mail_domain` for an AI app has `last_backup_at`, and no tool of `tetra_cli/mcp.py` restores mail.
- [ ] **Step 2: Run** both files. Expected: fail. **Step 3: Implement**, thin, with `MailService` for access and for making the mailbox. The restore commits before it starts, because the queue writes in a session of its own.
- [ ] **Step 4:** `UPDATE_SNAPSHOTS=1 pytest tests/test_openapi_snapshot.py`, read the difference (only the routes above), then `pytest tests/test_mail_backups_api.py tests/test_backups_api.py tests/test_plugin_guards.py tests/test_openapi_snapshot.py`. Expected: pass. **Commit** `feat(mail): backups of mailboxes in the API`.

---

### Task 8: The console

**Files:** create `mailbox-backups.tsx`, `deleted-mailboxes.tsx` (in `plugins/mail`), `mail-backup.tsx` (in `plugins/backups`); modify `mailboxes.tsx`, `admin-screen.tsx`, `backups-section.tsx`, `contract/mail.ts`, `contract/backups.ts`, `sample/mail.ts`, `sample/backups.ts`, `sample/backend.ts`, `plugins/core/activity-words.ts`; test `mailbox-backups.test.tsx`, `mail-tab.test.tsx`, `admin.test.tsx`, `sample/backend.test.ts`.

- [ ] **Step 1: Failing tests** for what people see:

| Where | What |
|---|---|
| A mailbox's Change menu | "Backups" opens a dialog titled with the address: "Last backup Today, 12:00", "Bring back mail from" with the times of the backups, "It is put in a new folder, “Restored 20 Dec”. Nothing that is there now changes." and "Calendars and contacts aren't brought back here." The button says "Bring back" |
| While it runs | "Waiting its turn", then "Bringing back mail", then `1,204 messages are in “Restored 20 Dec”.` It is read again by `useRefreshWhile` |
| Below the mailboxes, for owners and admins | "Bring back a deleted mailbox", only when there is one. The dialog says that it gets a new password, which `ShownOnce` then shows |
| Never backed up, or not set up | "Mail isn't backed up yet." and, for a platform admin, the link to Platform admin, Backups. Never a time or a zero |
| Platform admin, Backups | A card "The mail server" beside the panel's, with its last backup, "Every 6 hours" or "Once a day", and "Back up now". Without Mailcow: "Mailcow isn't on this server, so the panel doesn't back up its mail." |
| The top of that page | Without a recovery key: "Nothing is protected yet: no app, no mail and not the panel." Without a storage: "Everything is lost together with this server until a storage is connected." The project's Backups says the same of its own apps |

- [ ] **Step 2: Run** `pnpm -s vitest run --maxWorkers=2 --testTimeout=60000 src/plugins/mail src/plugins/backups src/sample`. Expected: the new ones fail.
- [ ] **Step 3: Implement**, with the sample answering the same endpoints: one deleted mailbox, and one restore that is done. No file outside `src/plugins` imports a plugin.
- [ ] **Step 4:** The same tests, `pnpm -s typecheck`, `pnpm -s lint`. Expected: pass. Then look at it on sample data: wide, on a phone, dark, and with the keyboard alone. **Commit** `feat(console): bring back mail from a backup`.

---

### Task 9: The CLI, the documents and the real test

**Files:** modify `tetra_cli/client.py`, `tetra_cli/cli.py`, `docs/OPERATIONS.md`, `CLAUDE.md`, `tests/test_real_mail.py`; create `.torsor/architecture/decisions/0027-mail-is-backed-up-whole.md`; test `tests/test_cli.py`.

- [ ] **Step 1: Failing tests** for `tetra mail backups ADDRESS` (time, messages, size, here, off the server, and the last restores), `tetra mail backups --deleted DOMAIN`, `tetra mail restore ADDRESS --from ID [--yes]` (says the folder first, asks, prints a new password once), `tetra backup mail [--now] [--every 6|24]`, and a line "The mail" in `tetra backup status`. A prefix of an id is enough, as for the other backups.
- [ ] **Step 2: Run, implement, run.** Expected: fail, then pass.
- [ ] **Step 3: The documents.** "Mail" under "Backups" in `OPERATIONS.md`: what is in it, what isn't, when, how a mailbox comes back, that a restore of the whole server is still by hand, how a customer's mail is erased from backups, and that Docker 26 is needed. "Mail" leaves its list of what isn't backed up. The ADR gives the three ways and why it is this one. `CLAUDE.md` gets the commands and one line on `mail.py` and `mailboxes.py`.
- [ ] **Step 4: The real test.** `test_real_mail.py` gets `test_the_panel_backs_it_up_and_brings_ana_back`: `BackupRunner.enqueue_mail` and `Mailboxes.accept` and `run` against the throwaway Mailcow, from this server first and then from the second folder that stands in for the storage. All hashes match, `_restored` is gone, and no container is left. The trial's tests stay: they say which Mailcow broke what.
- [ ] **Step 5:** All backend tests, `ruff check .`, `pnpm console:check` and `pnpm web:check`, each read to its end. **Commit** `docs: backups of mail`.
- [ ] **Step 6: One review of the whole branch** by a fresh reviewer, with "Review focus" above. Fixes with a test that failed first.

---

## After it is built

Each of these needs the owner's yes at that time: the pull request, merging it, putting it live, the first backup of live mail, and bringing back a mailbox made for the purpose. Without a recovery key nothing starts by itself.

## Findings of the trial

Run on GitHub's machines with a real Mailcow 2026-05c and 2026-12a (Dovecot 2.3.21.1 in both), and read in the
sources of restic 0.20.0, Dovecot and Mailcow. Where a task above says otherwise, this is what was built.

**Copying**

- restic says nothing of a message that is renamed between its listing of a folder and its look at the file, and ends
  with 0. In one pass over a folder where 15,000 names changed all the time, up to 10,972 messages were absent. So the
  number comes from comparing the names on the disk with those in the backup, not from restic's errors. The first
  pass is kept until a later one has at least as much, three passes at most.
- Its error lines are neither the number of messages nor of folders. With exit code 3 the backup is there, and is good
  when every line is about a file that went away. If not, the panel now forgets that backup, since nobody would know
  of it.
- `du` and `find` end with 1 when a file goes away, and still answer.

**Bringing back**

- The command: `doveadm -o plugin/acl= -o plugin/quota= import -u ADDRESS -s maildir:FOLDER:INDEX=MEMORY:BROKENCHAR=^
  "Restored 20 Dec" all`, then `doveadm quota recalc -u ADDRESS`. All 217 messages came back with their flags and
  dates, encrypted ones and plain ones, in all folders. What was in the mailbox didn't change.
- Without `plugin/quota=` Dovecot crashes halfway (134) when the mailbox gets full, with messages already in it, and
  Mailcow writes people a warning at 80 percent. So the panel looks for room itself, twice: when asked and when the
  turn comes.
- Without `plugin/acl=` the sharing of today can become that of the backup. With it nothing changed.
- Without `BROKENCHAR` a folder such as `example.com` doesn't come back. With it the folder is called `example^2ecom`,
  and is renamed afterwards.
- The import has no check for messages that are there already: into the same folder everything comes twice. So the name
  is always new, and the numbers before and after are compared.
- Messages are linked, not copied, when the folder is Dovecot's own. Files must not be removed while an import runs,
  or the mailbox's size is counted wrong.
- Deleting a mailbox puts its files into `/var/vmail/_garbage`. One that is made again with the same address gets the
  old mail back from a backup.

**Docker**

- One folder of a volume needs Docker 26 or newer, both the command and the engine. An older engine shows the whole
  volume and says nothing, so the panel asks for the version, and looks that the folder is empty before it writes.
- A folder that isn't there ends with 127 and names a path of the server, which people don't get to read.
