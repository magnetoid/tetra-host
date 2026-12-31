# Panel on PostgreSQL, part 1: the code runs on both

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The panel's code and its whole test suite run on PostgreSQL as well as on SQLite, and CI proves it for every pull request. Nothing changes on a live server.

**Architecture:** On PostgreSQL the schema comes only from Alembic: an empty database gets a frozen picture of the tables at `0033` and then every later migration. `init_db()` there checks the version and fills in the rows it always did. The places where SQLite's single writer hid a race get a lock, a constraint that is answered, or an order of reading that can't go wrong.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, asyncpg, aiosqlite, Alembic, pytest, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-30-panel-on-postgres-design.md`, step 1 of "Order of work". The server's container, moving the rows, `deploy.sh`, the restore script, the wait at the start and the ADR are part 2 and get a plan of their own.

## Global Constraints

- Python 3.11, SQLite 3.26 and PostgreSQL 17. No new dependency.
- SQLite behaves as today, also a file that the live panel wrote: same tables, same `alembic upgrade head`, same start.
- `init_db`, `close_db`, `_REPO_ROOT` and `ALEMBIC_INI` can still be imported from `app.db.session`.
- No new migration. The newest stays `0033_variables_seen`.
- Texts for people: sentence case, no em dashes, "team" and "account".
- No password, key or row value in a log or an error.
- Tests on PostgreSQL use a server named in `DATABASE_URL` and touch only databases named after the one in it.

## What the plan decides beyond the spec

- **The tables at `0033` are frozen in a file** (`alembic/tables_at_0033.py`), made once from the models by Alembic itself. Creating from today's models would make `alembic check` compare the models with themselves, and a forgotten migration would pass.
- **A database that is newer than the code starts, with a warning.** After a deployment is taken back the old code meets the new tables, which works today and must go on working. Only a database that is behind is refused.
- **The dump of the panel's own database is part of this plan** and not of the next: a tenth of the failing tests are about it. It uses the names that part 2 gives the container: stack `tetra-panel-db`, service `db`.
- **Nothing deletes a team or a person today.** A person is only switched off, and a team stays. So the order of deleting matters for projects and environments alone (Task 6).
- **Due jobs and the mail queue are guarded inside the one process** the panel is. That is enough until a worker of its own exists; its design has to bring a lock in the database.
- **Pressing "Back up now" twice at once** can queue a backup twice, today as well. It is harmless and stays.

## Review Focus

- The listing of services runs while a deployment puts a new app into a project: the app stays where the person put it. (Task 5)
- A project is deleted in the moment something is put into it. The person gets a sentence, and nothing points at a project that is gone. (Task 6)
- Two people take the same name, domain or invitation at once: one gets it, the other a sentence, nobody a 500. (Tasks 6, 7)
- A database that is empty, behind, ahead, or has tables but no version. (Task 2)
- An old SQLite file with numbered teams still starts and upgrades. (Tasks 1, 2)

## Files

| File | What it is for |
|---|---|
| `app/db/session.py` | Engine, sessions, `init_db` (shrinks) |
| `app/db/versions.py` (new) | Which migration a database is at, and what that means for the start |
| `app/db/first_rows.py` (new) | The rows every start makes sure of: plans, the platform's team, a platform admin |
| `app/db/old_sqlite.py` (new) | `create_all` and the `ALTER`s for SQLite files from before Alembic |
| `alembic/tables_at_0033.py` (new) | The tables of a new database |
| `tests/databases.py` (new) | Makes, copies and drops test databases of both kinds |

---

### Task 1: The rows of the start, written with the models

**Files:**
- Create: `app/db/first_rows.py`, `app/db/old_sqlite.py`
- Modify: `app/db/session.py:50-415`
- Test: `tests/test_first_rows.py`; unchanged and green: `tests/test_migration_tenants_plans.py`, `tests/test_privilege_escalation.py`, `tests/test_team_ids.py`

**Interfaces:**
- Produces: `first_rows.make_sure(connection: Connection) -> None` (plans, plan of a team without one, platform admin, platform team, limits of apps; idempotent); `old_sqlite.bring_up(connection: Connection) -> None` (`create_all`, stamp when there is no version, the `ALTER`s, and the first team of an old file).

- [ ] **Step 1: Write the failing test.** It compiles every statement of `make_sure` for PostgreSQL, so it needs no server:

```python
def test_no_statement_puts_a_number_into_a_yes_no_column():
    """PostgreSQL refuses it. SQLite can't tell."""
    said = statements_of(first_rows.make_sure)   # collects str(statement) with before_cursor_execute
    assert said
    assert not [s for s in said if re.search(r"is_(platform_scope|archived|active)\s*=\s*[01]\b", s)]
```

  The insert of plans is checked by its parameters: `is_archived` is `False`, `created_at` is a time with a zone.
- [ ] **Step 2:** `pytest tests/test_first_rows.py -q`. Expected: FAIL, no module `first_rows`.
- [ ] **Step 3:** Move the code. `_seed_default_plans`, `_backfill_task14` without the `is_active` part, and `_backfill_task31` become Core statements on `Plan`, `Tenant`, `AdminUser` and `TenantResource` in `first_rows.py`, with their comments: they explain a security rule and stay word for word. Everything with `ALTER`, `is_active`, orphaned admins and `create_all` goes to `old_sqlite.py`.
- [ ] **Step 4:** `pytest tests/test_first_rows.py tests/test_migration_tenants_plans.py tests/test_privilege_escalation.py tests/test_team_ids.py tests/test_bootstrap_role.py -q`. Expected: PASS.
- [ ] **Step 5:** Commit `refactor: the rows of the start are written with the models`.

### Task 2: On PostgreSQL the schema comes only from migrations

**Files:**
- Create: `alembic/tables_at_0033.py`, `app/db/versions.py`
- Modify: `alembic/env.py`, `app/db/session.py` (`init_db`)
- Test: `tests/test_database_version.py`

**Interfaces:**
- Consumes: `first_rows.make_sure`, `old_sqlite.bring_up`.
- Produces: `versions.of(connection) -> str | None`; `versions.newest() -> str`; `versions.ready_to_start(connection) -> None`, raising `DatabaseNotReady(RuntimeError)`; `tables_at_0033.create(op) -> None`.

- [ ] **Step 1: Write the failing tests.** Those marked `needs_postgres` (Task 3) run on PostgreSQL only, the others on a stand-in that answers with a version and a list of tables.

| Test | Asserts |
|---|---|
| `test_an_empty_database_is_refused` | `DatabaseNotReady`, text `The panel's database is empty. Run: .venv/bin/alembic upgrade head` |
| `test_one_that_is_behind_is_refused` | text `The panel's database is at 0032_app_volumes and needs 0033_variables_seen. Run: .venv/bin/alembic upgrade head` |
| `test_one_that_is_newer_than_the_code_starts` | no error, one warning that names the unknown version |
| `test_tables_without_a_version_are_refused` | text `The panel's database has tables but no version. Nothing was changed.`; `alembic upgrade head` refuses the same way |
| `test_upgrade_makes_a_new_database` (`needs_postgres`) | after `upgrade head` the version is the newest and all tables of `Base.metadata` exist |
| `test_the_models_and_the_migrations_agree` (`needs_postgres`) | `alembic check` ends without an error |
| `test_init_db_makes_no_table` (`needs_postgres`) | on an empty database it raises, and there are no tables afterwards |

- [ ] **Step 2:** `pytest tests/test_database_version.py -q`. Expected: FAIL, no module `versions`.
- [ ] **Step 3:** Make `tables_at_0033.py` once, with Alembic's `produce_migrations` and `render_python_code` from an empty database, and check that its header says how it was made and that it is never edited. In `env.py`, online only: when the database is PostgreSQL and has no tables, call `create`, stamp `0033_variables_seen`, and go on with `run_migrations()` in the same transaction. Give the connection `lock_timeout = '120s'` there, the patience SQLite already has.
- [ ] **Step 4:** In `env.py` replace `compare_server_default=True` with a function: a JSON column's defaults are compared as text, everything else returns `None`, which leaves it to Alembic.
- [ ] **Step 5:** `init_db`: SQLite calls `old_sqlite.bring_up`, anything else `versions.ready_to_start`; both then `first_rows.make_sure`.
- [ ] **Step 6:** `pytest tests/test_database_version.py tests/test_alembic.py tests/test_backup_models.py -q`. Expected: PASS, `needs_postgres` skipped on SQLite.
- [ ] **Step 7:** Commit `feat: on PostgreSQL the schema comes only from migrations`.

### Task 3: The suite runs on either database

**Files:**
- Create: `tests/databases.py`
- Modify: `tests/conftest.py:35-68`, `pytest.ini`, `app/config.py`, `app/db/session.py` (`get_engine`), `.env.example`
- Modify, tests that open the file themselves: `tests/test_team_ids.py`, `tests/test_alembic.py`, `tests/test_bootstrap_role.py`, `tests/test_migration_tenants_plans.py`
- Modify, tests with a team that doesn't exist: `tests/test_storage_api.py`, `tests/test_mailbox_restore.py`, `tests/test_ai_apps.py`, `tests/test_panel_access.py`

**Interfaces:**
- Produces: setting `database_pool_size: int = 10` (`DATABASE_POOL_SIZE`; 0 means no pool; otherwise twice as many more may open); markers `needs_postgres` and `needs_sqlite`; `databases.new()`, `databases.copy()`, `databases.forget()`.

- [ ] **Step 1:** Write `tests/test_databases.py::test_every_test_starts_with_a_database_of_its_own`: two tests in one file that each add a team called `Only here` and count one. Run with `DATABASE_URL=postgresql://…`. Expected: FAIL while the fixture copies a file.
- [ ] **Step 2:** `databases.py`: for SQLite what `conftest.py` does now; for PostgreSQL an `asyncpg` connection to the database `postgres` that drops (`WITH (FORCE)`) and creates `<name>` from the template `<name>_new`. It refuses a name that doesn't begin with `test_`. `new()` runs `alembic upgrade head` and `init_db()`.
- [ ] **Step 3:** `conftest.py` sets `DATABASE_POOL_SIZE=0` on PostgreSQL, because every test has an event loop of its own and `asyncpg` stays with the one it began in. `test_many_questions_at_once_are_all_answered` sets it to 10 and so also proves that the real pool doesn't lock itself up.
- [ ] **Step 4:** Mark tests of the SQLite file with `needs_sqlite`; insert `true` and `false` with bound values; give rows a team that exists. No assertion gets weaker.
- [ ] **Step 5:** Run the listed files on both. Expected: PASS on both, except `test_mail_backup.py`, `test_mailbox_restore.py` and `test_panel_backup.py` on PostgreSQL, which Task 4 repairs.
- [ ] **Step 6:** Commit `test: the suite runs on SQLite and on PostgreSQL`.

### Task 4: The panel's backup holds a dump of PostgreSQL

**Files:**
- Modify: `app/modules/backups/panel.py`, `app/modules/backups/runner.py:390`, `tests/backup_helpers.py`
- Test: `tests/test_panel_backup.py`

**Interfaces:**
- Consumes: `DockerEngine.exec_to_file(project, service, script, path)`.
- Produces: `panel.copy_into(folder: Path, engine: DockerEngine) -> None`; `panel.PANEL_DB_STACK = "tetra-panel-db"`, `panel.PANEL_DB_SERVICE = "db"`, `panel.DUMP = "tetra_host.dump"`.

- [ ] **Step 1: Write the failing tests** (`needs_postgres`; the engine in `World` writes a small file for this one script):

| Test | Asserts |
|---|---|
| `test_it_holds_a_dump_the_settings_and_the_files_of_apps` | names `["secret.env", "stacks", "tetra_host.dump"]` |
| `test_the_password_is_in_no_command` | the script has `pg_dump --format=custom` and the user and database names, never the password |
| `test_a_dump_that_failed_or_is_empty_is_no_backup` | the backup ends as `error` with `The panel's database couldn't be copied.`, and nothing reaches the store |

- [ ] **Step 2:** Run them on PostgreSQL. Expected: FAIL with `Only the SQLite database can be backed up so far.`
- [ ] **Step 3:** Implement. Inside the container `pg_dump` connects through its own socket and needs no password. After it, `pg_restore --list` reads the dump there; an answer without tables counts as failed.
- [ ] **Step 4:** `pytest tests/test_panel_backup.py tests/test_mail_backup.py tests/test_mailbox_restore.py tests/test_backup_restore.py -q` on both. Expected: PASS.
- [ ] **Step 5:** Commit `feat(backups): the panel's backup knows PostgreSQL`.

### Task 5: The listing of services never loses one that was just put somewhere

`sync()` reads the apps, then the rows of the index, and deletes rows without an app. SQLite shows one moment to all of
it. PostgreSQL shows each question the newest state, so an app that is placed between the two questions loses its place
and comes back in a project of its own.

**Files:**
- Modify: `app/modules/workspaces/service.py` (`sync`), `app/modules/workspaces/api.py:146-163`, `app/modules/console/service.py:133-146`
- Test: `tests/test_index_at_once.py`

**Interfaces:**
- Produces: `WorkspaceService.sync() -> bool`: `False` when somebody else is at it, and then nothing was done.

- [ ] **Step 1: Write the failing tests** (`needs_postgres`):

| Test | Asserts |
|---|---|
| `test_an_app_placed_meanwhile_keeps_its_place` | another session commits a resource and its place in `shop`/`production` after `sync` read the resources; after `sync` the app is still in `shop` |
| `test_two_listings_at_once_do_the_work_once` | while one holds the turn, the second answers `False` at once, raises nothing and logs no error |
| `test_a_row_that_somebody_else_removed_is_no_error` | the row goes in another session between reading and deleting; `sync` ends normally |

- [ ] **Step 2:** Run. Expected: the first FAILS with the app in a project called like itself.
- [ ] **Step 3:** At the start of `sync`, on PostgreSQL, `pg_try_advisory_xact_lock(hashtext('tetra-index'))`. Read the ids of the index rows **before** anything else, and at the end delete only those of them that have no app, with one `delete(...).where(WorkspaceApp.id.in_(gone))`, in groups of 500 for SQLite's limit on values.
- [ ] **Step 4:** `pytest tests/test_index_at_once.py tests/test_workspaces.py tests/test_console*.py -q` on both. Expected: PASS.
- [ ] **Step 5:** Commit `fix: a listing doesn't take an app out of the project it was just put in`.

### Task 6: Projects, environments, databases and domains, when two ask at once

**Files:**
- Modify: `app/modules/workspaces/service.py` (`create_project`, `create_environment`, `delete_project`, `delete_environment`), `app/modules/databases/service.py` (`create_for_tenant`), `app/modules/domains/service.py` (`add_for_tenant`), `app/modules/mail/service.py:369`
- Test: `tests/test_two_at_once.py`

**Interfaces:**
- Consumes: `QuotaService(session, tenant_id).wait_turn()`.
- Produces: `tests/two.py: async def at_once(first, second) -> tuple[object, object]`, which runs two pieces of work in sessions of their own and gives back results or exceptions.

- [ ] **Step 1: Write the failing tests** (`needs_postgres`, except those marked both):

| Test | Asserts |
|---|---|
| `test_one_project_name_for_two` | one project; the other gets `WorkspaceError` 409 `A project named 'shop' already exists.` |
| `test_one_environment_name_for_two` | the same for `staging`, with that method's own text |
| `test_the_last_free_database_goes_to_one` | with a limit of 1, one database; the other gets 402 with the text of `_check_quota` |
| `test_one_database_name_for_two` | one database; the other 409 |
| `test_one_address_for_two_teams` | one domain; the other 409 `This domain is already claimed.` |
| `test_a_project_isnt_deleted_under_an_app_that_arrives` | either the app is placed and deleting answers 409, or the project is gone and placing answers 404; never a row that points at nothing |
| `test_a_project_goes_with_its_environments` (both) | deleting a project with two empty environments and places on the map leaves no row of it |
| `test_mailboxes_of_a_domain_go_whatever_their_letters` (both) | removing `shop.example` also removes the row `Ana@Shop.example`, and `ana@eshop.example` stays |

- [ ] **Step 2:** Run. Expected: FAIL with `IntegrityError`, or with two databases.
- [ ] **Step 3:** Names and addresses: the insert goes in `session.begin_nested()`, and `IntegrityError` becomes the refusal that the check before it gives. Databases: `wait_turn()` before the name and the limit are looked at. Deleting a project or an environment: `wait_turn()` first, and a flush between environments and their project. `place` runs under the same turn wherever it doesn't yet. The mail query compares `func.lower(external_id)` with `endswith("@" + domain, autoescape=True)`.
- [ ] **Step 4:** `pytest tests/test_two_at_once.py tests/test_workspaces.py tests/test_databases.py tests/test_domains*.py tests/test_mail*.py -q` on both. Expected: PASS.
- [ ] **Step 5:** Commit `fix: of two who take the same name at once, the second gets an answer`.

### Task 7: Invitations and new accounts, when two ask at once

**Files:**
- Modify: `app/modules/team/service.py` (`accept_invite`, `revoke_invite`), `app/modules/auth/service.py` (`signup`)
- Test: `tests/test_two_at_once.py`

**Interfaces:**
- Consumes: `at_once`.
- Produces: `TeamService._take(invite: TenantInvite, status: str) -> bool`: an `UPDATE` with `status = 'pending'` in its condition; `True` when this one changed it.

- [ ] **Step 1: Write the failing tests** (`needs_postgres`):

| Test | Asserts |
|---|---|
| `test_an_invitation_is_used_once` | somebody who was removed accepts twice at once with two passwords: one works, the other gets 404 `This invite link is invalid or has expired.` |
| `test_an_invitation_taken_back_meanwhile_lets_nobody_in` | accepting and revoking at once: never both, and no member when it was revoked |
| `test_two_new_accounts_of_one_name` | two sign-ups named `Acme` with two addresses give slugs `acme` and `acme-2`, no error |
| `test_two_new_accounts_of_one_address` | one account; the other gets `None`, and no team is left without a person |

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** `accept_invite` calls `_take` before it touches the person, in the same transaction, so a refusal afterwards gives the invitation back. `signup` puts the team in a nested transaction and asks for the next free slug when that one was just taken, at most five times.
- [ ] **Step 4:** `pytest tests/test_two_at_once.py tests/test_team*.py tests/test_auth.py tests/test_signup.py -q` on both. Expected: PASS.
- [ ] **Step 5:** Commit `fix: an invitation lets one person in, also when it is used twice at once`.

### Task 8: The places that have a lock already, proven

Names of apps, limits of a plan, owners, sign-in codes and AI credit are guarded in the code today. No test has shown
that the guard holds when two really write at once.

**Files:**
- Test: `tests/test_two_at_once.py`
- Modify: only what a test shows to be broken

**Interfaces:**
- Consumes: `at_once`.

- [ ] **Step 1: Write the tests** (`needs_postgres`):

| Test | Asserts |
|---|---|
| `test_the_last_free_app_goes_to_one` | with a plan of one app, two reservations at once: one stays, the other gets `QuotaExceeded` |
| `test_one_app_name_for_two_teams` | one team gets the name, the other the refusal it gets today when the name is taken |
| `test_a_team_keeps_an_owner` | two owners make each other a member at once: one works, the other gets `LAST_OWNER` |
| `test_a_sign_in_code_works_once` | the same code twice at once: one `True`, one `False`; the same for a backup code |
| `test_credit_counts_both` | a top-up of 500 and a debit of 200 at once leave 300 and two entries |
| `test_a_job_that_still_runs_isnt_started_again` | two rounds of the scheduler for one minute call the address once |
| `test_a_message_is_sent_once` | two calls of `send_due` at once deliver a waiting message once |

- [ ] **Step 2:** Run each ten times. These may pass at once, because the guard is there. To show that a test can fail, take its guard out in a scratch copy, see it fail, and note that in the ledger.
- [ ] **Step 3:** Repair what fails for real, with `wait_turn`, a locked row or a condition in the `UPDATE`.
- [ ] **Step 4:** `pytest tests/test_two_at_once.py tests/test_quota.py tests/test_older_sqlite.py -q` on both. Expected: PASS.
- [ ] **Step 5:** Commit `test: what is guarded against two at once, holds on PostgreSQL`.

### Task 9: CI proves it

**Files:**
- Create: `scripts/ci/part-of-tests.sh`
- Modify: `.github/workflows/ci.yml`, `docs/OPERATIONS.md` (developer part), `CLAUDE.md` (Persistence, Tests), `docs/architecture/roadmap.md` (phase 2)

**Interfaces:**
- Produces: `scripts/ci/part-of-tests.sh N OF`, which prints the test files of one part; all parts together are every `tests/test_*.py` once.

- [ ] **Step 1:** Write `tests/test_ci_parts.py::test_every_file_is_in_exactly_one_part`. Run it. Expected: FAIL, no script.
- [ ] **Step 2:** The script, and a job `backend-postgres` ("Backend on PostgreSQL 17") with a matrix of four parts: a `postgres:17` service with `--locale-provider=builtin --locale=C.UTF-8`, so that names sort as they do in SQLite; `DATABASE_URL=postgresql://…/test_panel`; ruff isn't repeated.
- [ ] **Step 3:** The job `backend` stays the full run on SQLite, `backend-older-system` too.
- [ ] **Step 4:** The whole suite on both databases, locally, in four parts each. Expected: no failure; skipped are only tests marked for the other database and those that need a real Docker.
- [ ] **Step 5:** Say in `CLAUDE.md` where a schema change goes and how the suite runs on PostgreSQL. Commit `ci: every pull request is tested on PostgreSQL too`.

## After the last task

An independent review of the whole branch with the Review Focus above, one round of repairs with tests that fail first,
and the suite on both again. A pull request, merging and deploying each need the owner's yes. A deployment of this part
leaves the live panel on SQLite.
