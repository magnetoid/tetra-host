# The panel keeps its data in PostgreSQL

Status: approved by the owner on 31 December 2026.

Carries out decision 7 of the roadmap ("Postgres as the system of record; schema changes only through Alembic") for one
server. The worker and the task table of roadmap phase 2 are not part of it.

## Why

The panel's own database is one SQLite file. SQLite lets one thing write at a time, so a deployment, the minute's
counting, a backup and a person who clicks wait for each other, and code all over the panel is shaped around that. A
second process or a second server can't share the file safely. Changes to the schema come from two places, `init_db()`
at the start and Alembic, and only one of them leaves a record.

The database is small now, so moving it takes seconds. It only grows.

**It works when** the live panel runs on PostgreSQL with every row it had, sites and mail never noticed, a backup of it
has been restored once, and the whole test suite passes on PostgreSQL in CI for every pull request.

## Goals

1. The panel in production uses PostgreSQL, in a container of its own on the same server.
2. Every row comes over, and a check compares all of them before the panel starts on the new database.
3. There is a tried way back.
4. In production the schema changes only through Alembic.
5. Backups of the panel, before each deployment and nightly, work as they do now.

## Not goals

- Databases of customers, Mailcow's and Plesk's: nothing about them changes.
- A second copy of the database that takes over (replication), and restoring to any minute.
- A worker process of its own. This makes it possible, a later design adds it.

## What was tried and seen

- The live data fits PostgreSQL's stricter rules: no text longer than its column, no missing required value, no wrong
  type, no row that points at nothing.
- The models create their tables on PostgreSQL without a change.
- `init_db()` stops there: four statements in `app/db/session.py` write 0 and 1 into yes/no columns.
- `alembic upgrade head` on an empty PostgreSQL stops at `0002`: the baseline is empty and expects tables made elsewhere.
- `alembic check` stops too: it compares defaults of JSON columns, which PostgreSQL can't do as written.
- Several parts are ready: `asyncpg` is installed, `DATABASE_URL` accepts `postgresql://`, `quota.wait_turn` takes a
  PostgreSQL lock, and the inserts of the map and of AI credit know both.
- The whole suite ran on PostgreSQL 16 in a changed copy of the code: of 3585 tests 3508 passed, 42 were skipped and
  35 didn't pass. None of them points at a query that PostgreSQL can't run. The causes:
  - the panel's backup refuses anything but SQLite (`app/modules/backups/panel.py`), and the tests of mail backups and of
    a mailbox's restore count on that backup;
  - tests that put a row in for a team that doesn't exist. PostgreSQL enforces references, SQLite as we use it doesn't;
  - tests that open the SQLite file themselves, or write 0 and 1 into yes/no columns;
  - three where the trial's server ran out of connections, because the trial had no pool;
  - one that depends on timing. It passed three times out of three when repeated alone.
- The trial took 41 minutes on a busy computer, against 12 to 15 for SQLite there. Each test makes its own database.

## Approaches

| | For | Against |
|---|---|---|
| **PostgreSQL in a container of its own** (chosen) | The version is ours and pinned; the same tools as for databases of customers; easy to move to a second server | The panel now needs Docker to start |
| PostgreSQL from the system's packages | Starts without Docker | Another version on each system; updated together with the system |
| One of the panel's own managed databases | Nothing new to build | The panel would need itself to be repaired |
| Stay on SQLite with write-ahead logging | Smallest | Still one writer and one process |
| MySQL, or Supabase | MySQL is known from Plesk; Supabase brings a screen | MySQL: a third dialect without a gain. Supabase: about ten containers around the same PostgreSQL |

**The price of the choice:** today the panel opens when Docker is down and can say so. After this it can't. Its service
waits for the database, and the log says plainly what is missing. Sites are down in that case either way.

## How it is built

### The database server

- `scripts/install-panel-db.sh` starts `tetra-panel-db`: a pinned `postgres:17`, its data in a volume of its own,
  `restart: unless-stopped`, a health check, a limit on memory and on the size of its log. Safe to run again.
- It listens on `127.0.0.1` only, on a port that is free, and is on none of the apps' networks. The user has a random password, made on
  the server and written straight into `.env`. It is never printed.
- The panel's user owns its database and is not a superuser.
- The name is among those that no app may take, and no label begins with `tetra`, which the router would read.
- `systemd/tetra-host.service`: `check-production.sh` waits up to 60 seconds for the database and then says what is wrong.
- A new major version of PostgreSQL is a job of its own (dump, new volume, restore), never a change of the image's tag.

### The schema

- On PostgreSQL `init_db()` creates and alters nothing. It checks that the database is at the newest migration, and
  refuses to start when it isn't, with the command that helps.
- `alembic upgrade head` on an empty database creates today's tables and marks them as the newest, and from then on
  applies migrations. The old migrations stay for SQLite files that are older.
- What `init_db()` also does with rows (default plans, the first admin, the platform's team) stays, written with the
  models instead of text, so both databases accept it.
- PostgreSQL enforces references between tables. The places that delete a team, a project, an environment or a person
  are looked at for the order in which they delete, each with a test.
- `alembic check` runs in CI on PostgreSQL. A model that changes without a migration fails there.
- SQLite stays for tests and for trying the panel out. `check-production.sh` warns about it for one release.

### Moving the rows

`python -m app.db.move_to_postgres --from FILE --check-only | --go`

1. Refuses unless the file is at the newest migration and the target is empty.
2. Opens the file read only and copies table by table, in the order that references need, in one transaction.
3. Times get their zone, which was always UTC. Counters continue after the highest number.
4. Reads both sides again and compares every row and every value. Any difference undoes everything.
5. Prints tables and counts, never values: rows hold encrypted keys and password hashes.

Two tables from the panel's first days that no code reads stay behind in the old file. The report names them.

### Several writers at once

Until now SQLite also hid races, by letting nobody else write. Each place that reads, decides and then writes is looked
at before the switch: names of apps, limits of a plan, owners of a team, invitations, sign-in codes, AI credit, due
jobs, the mail queue, and the listing of services. Each gets a constraint, a locked row or `wait_turn`, and a test with
two at once that runs on PostgreSQL. The special cases for "database is locked" stay as long as SQLite is supported.

### Backups

- `deploy.sh` makes a `pg_dump` before each deployment, reads it back with `pg_restore --list`, and keeps the last ten.
- The Backups plugin puts a dump in the panel's backup instead of the file. The same check, the same recovery key.
- `scripts/restore-panel-db.sh FILE` puts a dump into a new database, checks it and only then swaps the names. The old
  one stays until the next deployment. `docs/OPERATIONS.md` is rewritten to match.

### Tests

The suite runs on both databases in CI, in parallel jobs, the one on PostgreSQL split in parts so that it isn't slower. Each test gets a copy of a ready database, as now. A test
that is about SQLite itself is marked and runs only there.

## The switch on the live server

Before: both changes are merged and deployed, and the panel still runs on SQLite. A trial has moved a copy of the live
data into a throwaway database on the server and thrown it away afterwards. No deployment, backup or import is running.

1. Start the database server and create the tables.
2. Stop the panel. **From here the panel and the console don't answer.**
3. Copy the SQLite file aside, move the rows, compare all of them.
4. Change `DATABASE_URL`, start the panel, wait for `/ready`.
5. Look: number of teams, projects, apps and people, one project's page, the log, one job of the scheduler.
6. Make a dump and restore it into a throwaway database.

Expected: a few minutes without the panel. Sites, mail and DNS go on, because none of them asks the panel's database.
What is lost meanwhile: a push to GitHub in those minutes isn't deployed by itself, and visitors who come through the
router are counted afterwards from its log.

**Way back:** if a step fails before the panel starts, the old `DATABASE_URL` and the untouched file bring it back in
seconds. After it has started, going back loses what was written since, so step 5 happens at once and the owner is
asked before anybody uses it. After a day the way is only forward, from a dump. The old file stays for 30 days.

## Risks

| Risk | What is done |
|---|---|
| A race that SQLite hid | The list above, tests with two at once, the suite on PostgreSQL |
| The disk fills and PostgreSQL stops | It stops SQLite as well. The alert for a full disk is in the needs-attention design |
| `docker system prune` by hand | The container runs and its volume has a name; a prune takes neither while it runs. Noted in OPERATIONS |
| Somebody restores an old SQLite backup | The restore script refuses the wrong kind and says how to move it |
| Too many connections | A fixed pool in the panel, and room for migrations and dumps beside it |

## Order of work

1. **The code runs on both** (one pull request): schema start, the four statements, races, CI on both. Nothing changes live.
2. **The server side** (one pull request): the container, waiting at the start, dumps, restore, moving rows, docs, an ADR.
3. **Trial on the server** with a copy. Needs its own yes.
4. **The switch.** Needs its own yes, at a time the owner picks.

## For the owner to decide

1. PostgreSQL in a container of its own, as above. Recommended.
2. The schema of the live panel changes only through Alembic from then on. Recommended, and part of this design.
