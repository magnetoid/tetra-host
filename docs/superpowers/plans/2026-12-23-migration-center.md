# Migration Center, step 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A platform admin moves a Coolify app on this server to Tetra from the panel: found, checked, backed up, tried, switched with its visitors, watched and finished, and always able to go back until the end.

**Architecture:** The `importers` plugin grows. Reading Coolify moves behind a small `Source` interface; checks, backups and visitor switching become files of their own; `service.py` keeps the states. nginx is changed by a separate root program that the panel can only ask through a folder. The console gets one Platform admin section with two screens.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, pytest. Python 3.6 standard library and systemd for the root program. Next.js 16, React 19, vitest, Playwright. argparse and httpx in `tetra_cli`.

**Spec:** `docs/superpowers/specs/2026-12-23-migration-center-design.md`

## Global Constraints

- Before starting: at least 8 GB free on the Mac that builds it, or the browser tests fail for the wrong reason.
- Work in a git worktree on a branch from fresh `origin/main`. Commits are local. No push, no pull request, no deploy.
- Nothing on the server is touched. Installing the root program and every real move need the owner's yes at that time.
- Tests reach no provider, no Docker and no real nginx. One pytest at a time per folder, with `.venv/bin/python -m pytest`.
- Plugin key `importers`, API prefix `/api/v1/importers` and `tetra import` stay. The label is "Migration Center".
- Platform admins only, on every endpoint: `require_platform_admin` and `require_plugin("importers", level="platform")`.
- The loopback ports for visitors are 9200 to 9899. The disk keeps 20 GB free. A backup counts for 24 hours. At most 10 extra paths.
- Values of variables never reach an answer, a log, an error or a file outside the encrypted `secret_blob`.
- No step changes or deletes a volume or a folder of the source app.
- New columns and tables only in an Alembic migration.
- Interface text in plain words, sentence case, no em dashes. People see "team", never "tenant".
- Outside `apps/console/src/plugins/` nothing imports a plugin, a plugin imports no other plugin, and nothing imports `apps/web`. The sample backend answers the same endpoints as the real one.
- The root program runs with the server's own `/usr/bin/python3`, which is 3.6.8: no walrus, no `dataclasses`, no `capture_output`.

## Review Focus

1. A hostname in nginx written with different case, as a wildcard or a regular expression: treated as not found, never matched loosely (Task 4).
2. An app that answers 502 or 503 while it is live: the plan and the switch refuse, because "the same" would then prove nothing (Task 7).
3. A volume with file names holding spaces, newlines or a leading dash, and links that point outside: the archive restores them unchanged (Task 6).
4. Two admins press Switch at the same moment, or one presses twice: one step runs, the other gets 409 (Task 8).
5. A Postgres app whose user isn't `postgres`, or with several databases: all of them are in the backup and in the trial (Task 6).

## Files

| File | Job |
|---|---|
| `app/modules/importers/source.py` | New. `FoundApp`, `Source`: what any source must be able to do |
| `app/modules/importers/coolify.py` | New. Coolify's version of it |
| `app/modules/importers/checks.py` | New. Why an app can't move, as pure functions |
| `app/modules/importers/compare.py` | New. Reading and comparing answers |
| `app/modules/importers/backup.py` | New. Making, checking, restoring and deleting backups |
| `app/modules/importers/visitors.py` | New. Asks the root program and reads its answer |
| `app/modules/importers/{compose,host,service,routes,plugin}.py` | Changed |
| `app/services/app_locks.py` | New. Which apps can't be deleted or moved now |
| `scripts/route-helper/tetra_route.py`, `scripts/install-route-helper.sh` | New. The root program and its installer |
| `systemd/tetra-route.path`, `systemd/tetra-route.service` | New |
| `alembic/versions/0017_import_backups.py`, `app/models/import_run.py` | New table `import_backups`, new column `import_runs.step` |
| `tetra_cli/{cli,client,mcp}.py` | New commands and three reading tools |
| `apps/console/src/plugins/importers/`, `src/contract/importers.ts`, `src/sample/importers.ts` | New. The two screens |

---

### Task 1: A trial can't touch the live app

**Files:** Modify `compose.py`, `service.py` (`_build`, `_files_dir`). Test `tests/test_importer_compose.py`.

**Interfaces, produces:** `build_stack(..., loopback_only: bool = False)`; `CoolifyImporter._files_dir(project: str, *, stage: bool) -> str`, which gives `<stacks>/<project>-staging/files` for the trial; `ProxyRules(paths: list[str], unknown: list[str], redirects: dict[str, str])` and `proxy_rules(services) -> ProxyRules`.

- [ ] **Step 1: Failing tests**
  - `test_a_trial_opens_ports_only_on_the_server`: a service with `"8080:80"` and one with `"0.0.0.0:9146:25"`; with `loopback_only=True, port_offset=10000` the ports are `127.0.0.1:18080:80` and `127.0.0.1:19146:25`. Without it they are unchanged.
  - `test_a_trial_has_folders_of_its_own`: the bind targets of trial and production share no path.
  - `test_a_folder_outside_the_app_stops_the_move`: `/srv/shared:/data` raises `ComposeImportError` containing "a folder outside the app". `/var/run/docker.sock` does too.
  - `test_proxy_rules`, parametrised: `compress` and `redirectscheme` count for nothing; `basicauth`, `stripprefix`, `headers`, `forwardauth` and an invented `newthing` are in `unknown`; ``Host(`a.me`) && PathPrefix(`/api`)`` puts `/api` in `paths`, `PathPrefix(`/`)` doesn't; the redirect from Coolify's `1-<uuid>-to-non-www.redirectregex` gives `{"www.a.me": "a.me"}`, the opposite one `{"a.me": "www.a.me"}`, and any other `redirectregex` is in `unknown`.
- [ ] **Step 2:** `.venv/bin/python -m pytest -q tests/test_importer_compose.py`. Expected: the new tests fail.
- [ ] **Step 3: Implement.** The warning "outside the app dir; kept" becomes the refusal. Middlewares count only when a router names them.
- [ ] **Step 4:** Same command. Expected: all pass.
- [ ] **Step 5:** Commit `fix: a trial copy never shares folders or open ports with the live app`.

### Task 2: Copies are exact, and the old app can always start again

**Files:** Modify `host.py`, `service.py` (`_prepare`, `_cutover`, `_restore_source`), `app/services/docker_engine.py`. Test `tests/test_importer_service.py`, `tests/test_importer_host.py` (new).

**Interfaces, produces:** `HostOps.copy_files(src_dir, rels, dst_dir)` replaces what is there; `DockerEngine.networks_of(project) -> list[str]`; `CoolifyImporter._start_source(run)`.

- [ ] **Step 1: Failing tests**
  - `test_copying_a_folder_twice_gives_the_same_folder`: runs the script of `copy_files` with the local `sh` on temporary folders, twice, with a file deleted in between. Expected: no `data/data`, and the deleted file is gone from the copy.
  - `test_the_switch_copies_folders_after_the_stop`: in `FakeHost.calls` the bind copy comes after `compose stop` of the source.
  - `test_roll_back_when_the_network_is_gone`: `FakeHost` answers `compose start` with "network ... not found" until `network create`. The run ends `rolled_back` and the source runs.
  - `test_roll_back_when_the_containers_are_gone`: `compose start` finds nothing; the source comes back with `compose up` from the saved compose, with `--no-build` and `--pull never`.
- [ ] **Step 2:** Run both files. Expected: the new tests fail.
- [ ] **Step 3: Implement.** Copy each entry with `rm -rf -- "/dst/$f"` first, only below the destination. `_start_source` makes missing networks with the names and labels from the saved compose, then starts, then falls back to `up`.
- [ ] **Step 4:** Run both files. Expected: pass.
- [ ] **Step 5:** Commit `fix: imports copy folders exactly and can always start the old app again`.

### Task 3: Finding apps, and why one can't move

**Files:** Create `source.py`, `coolify.py`, `checks.py`. Modify `service.py`, `routes.py`. Test `tests/test_importer_sources.py`; sort the route in `tests/test_plugin_guards.py`.

**Interfaces, produces:**

```python
@dataclass(frozen=True)
class FoundApp:
    ref: str; name: str; group: str; addresses: list[str]; services: list[str]
    reasons: list[str]            # empty: it can move

class Source(Protocol):
    key: str; label: str
    async def find(self) -> list[FoundApp]: ...
    async def read(self, ref: str) -> SourceFiles: ...   # compose, env, directory
    async def stop(self, ref: str) -> None: ...
    async def start(self, files: SourceFiles) -> None: ...
    async def auto_deploy(self, ref: str) -> bool | None: ...

def reasons(files: SourceFiles, *, images: set[str], databases: set[str], other_apps: set[str],
            sites: dict[str, Site] | None) -> list[str]
```

`GET /importers/sources` answers `{helper: bool, busy: {runId, name, step} | null, apps: [...], earlier: [...]}`. Each app has `ref, name, group, addresses, services, reasons, run: {id, state, backedUp, trialPassed} | null`.

- [ ] **Step 1: Failing tests.** One per reason, with exactly this text: "An image is missing: web", "It has no address to compare", "Its address isn't in this server's nginx: a.me", "Its address already leads somewhere else: a.me", "Its nginx file also serves other sites: a.me", "Its addresses are split by path: /api", "Coolify's proxy asks for a password", "Coolify's proxy has a rule Tetra doesn't know: headers", "It uses a separate Coolify database", "It uses another Coolify app: shop", "It uses a folder outside the app", "It uses a volume from outside the app", "The helper that switches visitors isn't installed". Also: two reasons are both listed; an app with a port of its own needs no helper; temporary `sslip.io` addresses don't count as addresses; a folder without containers isn't listed; one unreadable app gets "Its Coolify files can't be read" and the others still show; several runs of one app show the newest, and finished ones are in `earlier`; no value from `.env` is anywhere in the answer; a team owner gets 403.
- [ ] **Step 2:** `.venv/bin/python -m pytest -q tests/test_importer_sources.py tests/test_plugin_guards.py`. Expected: fail.
- [ ] **Step 3: Implement.** Names from `coolify.resourceName` and `coolify.projectName`, skipping empty labels. All apps' files are read with one helper container, not one each, and the list answers within 5 seconds for 40 apps. `plan()` refuses with 422 and the reasons.
- [ ] **Step 4:** Same command. Expected: pass.
- [ ] **Step 5:** Commit `feat: the importer finds Coolify apps and says why one can't move`.

### Task 4: The root program for nginx

**Files:** Create `scripts/route-helper/tetra_route.py`, `scripts/install-route-helper.sh`, `systemd/tetra-route.path`, `systemd/tetra-route.service`. Modify `scripts/check-production.sh`. Test `tests/test_route_helper.py`.

**Interfaces, produces:** Request `data/route-requests/<uuid>.json`, answer `/var/lib/tetra-route/answers/<uuid>.json`:

```json
{"do": "check", "hosts": ["a.me", "www.a.me"]}
{"do": "route", "app": "harbor-shop", "hosts": {"a.me": {"port": 9201}, "www.a.me": {"to": "a.me"}}}
{"do": "back", "app": "harbor-shop"}
{"ok": true, "sites": {"a.me": {"state": "ready"}}, "error": ""}
```

`state` is `ready`, `absent`, `elsewhere` or `shared`. `main(root: str, run: Callable) -> int` takes the file root and the command runner, so tests use a temporary folder and a pretend nginx.

- [ ] **Step 1: Failing tests**, with invented site files in the tests:
  - `check` on each state, for `conf.d` and for a Plesk site whose names are only in the generated file. `proxy_ssl_server_name on;` is not a site called "on". `*.a.me` and `~^a` don't match `a.me`; `A.me` in a file does.
  - `route` changes `proxy_pass https://127.0.0.1:8445;` to `http://127.0.0.1:9201;`, drops the three `proxy_ssl_` lines, adds the redirect for `www`, leaves every other byte, keeps owner and mode, and reloads once.
  - Refused without a change: port 9199, 9900, 22 or `"9201; evil"`; a hostname with a slash, space, semicolon or newline; an app name with `../`; more than 50 hosts; more than 64 KB; no JSON; an unknown `do`; a file with another site in it; a file that is a link; a request that is a link or not a plain file; a `to` that isn't in the request.
  - `nginx -t` fails: every file is as before and nothing was reloaded. The reload fails: put back, tested and reloaded again.
  - `back` restores exactly. It refuses when the file was changed since, or when there is nothing of ours to undo. `route` twice keeps the first original.
  - Two files for one app: both or neither. The request is gone afterwards in every case, and answers older than a day are removed.
  - The file compiles as Python 3.6: `ast.parse(source, feature_version=(3, 6))`.
- [ ] **Step 2:** `.venv/bin/python -m pytest -q tests/test_route_helper.py`. Expected: fail.
- [ ] **Step 3: Implement.** Standard library only. Open requests with `O_NOFOLLOW`, check the type on the open file. Write through a temporary file in the same folder and rename. One lock for the whole run. Its copies are in `/var/lib/tetra-route/kept`, root only.
- [ ] **Step 4: Installer.** Copies the program to `/usr/local/libexec/tetra-route`, owned by root, mode 0755; makes the folders (answers 0755, kept 0700); installs and enables the path unit; prints what it did; does the same again without harm. `--remove` takes it away. `bash -n` and `shellcheck`, where available, are clean. `check-production.sh` only reports whether it is there, and never fails for it.
- [ ] **Step 5:** Run the tests. Expected: pass.
- [ ] **Step 6:** Commit `feat: a root helper that switches visitors in nginx`.

### Task 5: The panel asks the root program

**Files:** Create `visitors.py`. Modify `app/config.py`, `.env.example`, `checks.py`. Test `tests/test_importer_visitors.py`.

**Interfaces, produces:** `class Visitors: installed() -> bool; async check(hosts) -> dict[str, Site]; async route(app, hosts) -> None; async back(app) -> None`. Settings `IMPORT_ROUTE_REQUESTS=data/route-requests`, `IMPORT_ROUTE_ANSWERS=/var/lib/tetra-route/answers`.

- [ ] **Step 1: Failing tests:** a request appears whole (written beside, then renamed); an answer is matched by its id; an answer `ok: false` raises `ImporterError` with its text; no answer within 30 seconds raises "The helper that switches visitors didn't answer." and takes the request back; `installed()` is false without the answers folder; the answer for the list is kept for 30 seconds.
- [ ] **Step 2:** Run the file. Expected: fail. **Step 3:** Implement. **Step 4:** Run with `tests/test_importer_sources.py`. Expected: pass.
- [ ] **Step 5:** Commit `feat: the importer asks the helper about nginx`.

### Task 6: Backups, and a trial that starts from one

**Files:** Create `backup.py`, `alembic/versions/0017_import_backups.py`. Modify `import_run.py`, `service.py`, `docker_engine.py`. Test `tests/test_importer_backup.py`.

**Interfaces, produces:** `ImportBackup(id, run_id, status, size_bytes, files, error, created_at, finished_at, trial_passed_at)`, where `files` lists `{kind: "volume"|"files"|"postgres"|"mysql"|"nginx", name, file, sha256, bytes}`; states `backing_up` and `backed_up`; `ImportRun.step`; `Backups.make(run)`, `.verify(backup)`, `.restore_into_trial(run, backup)`, `.delete(run)`; `DockerEngine.deploy_stack(..., services: tuple[str, ...] = ())`.

- [ ] **Step 1: Failing tests**
  - What each volume becomes: one mounted at `/var/lib/postgresql*` is dumped, at `/var/lib/mysql` too, everything else is an archive. A database that doesn't run stops the backup with "The database db doesn't run, so it can't be backed up."
  - Postgres: the roles, then every database that isn't a template, by its own `pg_dump`, with `${POSTGRES_USER:-postgres}`. MySQL and MariaDB: `--all-databases --single-transaction --routines --triggers --events`, whichever dump tool the container has. No password is in any argument.
  - The archive script, run with the local `sh` and `tar` on a temporary folder with a file `-n a b`, one with a newline, a link to `/etc/hosts` and an empty folder: restored exactly, the link still a link.
  - The app's nginx files are kept too, read through a helper container; an app with a port of its own has none.
  - Files are 0600 in a 0700 folder. A failed backup leaves no files. A changed byte makes `verify` fail and the trial refuse.
  - The trial starts only its databases, waits until they answer, loads the dumps into empty volumes, then starts the rest. It never reads a source volume. The number of tables per database equals the live one, or the trial fails and says which database.
  - A passed trial sets `trial_passed_at` on that backup. A new backup has none.
  - Deleting is refused unless the run is finished, rolled back, failed or only planned.
  - `alembic upgrade head` and `downgrade -1` work on a copy with rows.
- [ ] **Step 2:** Run the file. Expected: fail.
- [ ] **Step 3: Implement.** Stream through the engine's gzip pipe, as managed databases do; nothing is held in memory. Roles may already exist in the trial, so only their file tolerates errors; the rest stops at the first one.
- [ ] **Step 4:** Run with `tests/test_importer_service.py`. The present tests now make a backup before the trial. Expected: pass.
- [ ] **Step 5:** Commit `feat: imports are backed up, and a trial proves the backup`.

### Task 7: Compare, switch, and switch back

**Files:** Create `compare.py`, `app/services/app_locks.py`. Modify `service.py`, `app/modules/console/service.py`, `app/modules/deploys/service.py`, `app/modules/apps/service.py`. Test `tests/test_importer_switch.py`, `tests/test_console_projects.py`.

**Interfaces, produces:** `Answer(status: int, location: str, kind: str)`; `Compared(host, path, live, copy, same)`; `async def read(url, host, path) -> Answer | None`; `summary["compared"]`; `request(..., confirm: str = "", auto_deploy_off: bool = False)`; `async def why_locked(session, tenant_id, project) -> str | None`.

- [ ] **Step 1: Failing tests**
  - Comparing: every address and every extra path; another status, redirect target or kind of content is different; `text/html; charset=utf-8` equals `text/html`; no more than 10 paths, each starting with `/`, without a host. A live app that answers 500 or higher on `/` stops the plan's trial and the switch with "The app isn't answering properly now: 502".
  - The switch is refused, each with its own text: no backup; a backup older than 24 hours; no passed trial of the newest backup; the wrong name typed; automatic deployment on, or unknown and not confirmed.
  - In order: compare, stop, copy volumes and folders, start, compare on its port, `route`, compare through nginx with the address's own name on port 443 of this server.
  - A failure at each of those six points ends with: nginx as before, the new app stopped, the old one answering, the reason on the run. If going back fails too, the run says "The old app didn't come back. Start it in Coolify now." and names the app.
  - An app with a port of its own never calls the helper.
  - Roll back: nginx first, then the old containers. Finish: also removes the trial and its data, keeps the source volumes and the backup.
  - While live: deleting the app, its environment or its project, and moving it, answer 409 "This app was moved from Coolify and is still being watched. Finish the move first." in the console API, the old `/api/v1` and the CLI. Restart, logs and variables work. After Finish all work.
- [ ] **Step 2:** Run both files. Expected: fail. **Step 3:** Implement. **Step 4:** Run with every `tests/test_importer_*.py`. Expected: pass.
- [ ] **Step 5:** Commit `feat: a switch takes the visitors along and goes back by itself when it fails`.

### Task 8: One at a time, enough space, and a panel that stops halfway

**Files:** Modify `service.py`, `app/main.py` (one call beside the one that resumes deployments). Test `tests/test_importer_interrupted.py`.

**Interfaces, produces:** `async def recover_interrupted() -> None`; `need_space(step, run) -> int`; `ImportRun.step`, one of `backup, trial, stop, copy, start, route, compare, back, finish`, saved before that part begins.

- [ ] **Step 1: Failing tests**
  - Two requests at once for any two runs: one 200, one 409 "harbor-shop is being switched. Wait until that is done." Claimed by one conditional UPDATE, tested with two sessions.
  - Space: free minus need must be at least 20 GB. Backup needs the size of the data, trial the same, switch the same. Otherwise 409 "Not enough space: 7 GB more is needed." Sizes are measured again at that moment.
  - A panel that stops at each value of `step`: after `recover_interrupted()` a backup or trial is `failed` and its half files are gone; a switch or roll back ends `rolled_back` with nginx as before and the old app running; a finish is `live` again if the new app answers.
  - Recovery runs in the background, so the panel answers at once, and a run it couldn't recover says what to do.
  - With the plugin switched off, a running step ends normally and a new one answers 404.
- [ ] **Step 2:** Run the file. Expected: fail. **Step 3:** Implement. **Step 4:** Run all importer tests. Expected: pass.
- [ ] **Step 5:** Commit `feat: imports survive a restart of the panel`.

### Task 9: API, CLI and MCP

**Files:** Modify `routes.py`, `plugin.py`, `tetra_cli/{cli,client,mcp}.py`. Test `tests/test_importer_api.py`, `tests/test_cli.py`, `tests/test_mcp.py`; snapshots.

**Interfaces, produces:** `POST /importers/coolify {app_uuid, project, team?, paths?, stage_exclude?}`; `POST /importers/runs/{id}/{backup|stage|cutover|rollback|finalize}`, with `{confirm, auto_deploy_off}` for `cutover`; `PUT /importers/runs/{id}/paths`; `DELETE /importers/runs/{id}/backup`. A run's answer gains `team`, `step`, `backup`, `compared`, `can: [...]`, `whyNot: {action: text}`, `secondsOffline`, `warnings`. Item `importers.migrations`, label "Migration Center", in `admin_sections`.

- [ ] **Step 1: Failing tests:** runs of every team are listed with the team's name; an unknown or archived team is 422; `can` and `whyNot` agree with what the action answers, in every state; the audit log has a row for each step and each refusal; no secret is in any answer. CLI: `tetra import sources`, `backup`, `--team`, `--path` (repeatable), `cutover` asks for the name, `--yes <name>` answers it, `--auto-deploy-off`. MCP: `import_sources`, `import_runs`, `import_run` exist and no tool can start a step, also with `--allow-writes`.
- [ ] **Step 2:** Run the three files. Expected: fail. **Step 3:** Implement. Keep the item out of the manifest until Task 10, whose screen it needs.
- [ ] **Step 4:** Run them with `tests/test_plugin_guards.py`; then `UPDATE_SNAPSHOTS=1` for `tests/test_openapi_snapshot.py` only, and read the difference: only `/importers` changed. Expected: pass.
- [ ] **Step 5:** Commit `feat: the whole move in the API, the CLI and, to read, for agents`.

### Task 10: The list of apps

**Files:** Create `src/contract/importers.ts`, `src/plugins/importers/{index.ts,migrations-screen.tsx,app-list.tsx,plan-form.tsx}`, `src/sample/importers.ts`. Modify `src/plugins/registry.ts`, `src/sample/backend.ts`, the manifests snapshot, `plugin.py`. Test `src/plugins/importers/migrations.test.tsx`, `src/sample/backend.test.ts`.

- [ ] **Step 1: Failing tests:** four counts (apps, moved, can move, can't yet); each app with its addresses and state in words; "Why" opens the reasons as a list; search by name or address and a filter by state; Plan asks for the name and the team, shows a refusal beside the field; "Another move is running" names it and disables what would start one; no apps: "No Coolify apps were found on this server."; helper missing: one notice with the installer's name; only a platform admin makes a request. The sample has an app in every state.
- [ ] **Step 2:** `pnpm --dir apps/console exec vitest run src/plugins/importers src/sample`. Expected: fail.
- [ ] **Step 3: Implement** with the present Card, Table, Badge and Empty. Then `UPDATE_SNAPSHOTS=1 .venv/bin/python -m pytest -q tests/test_plugin_manifests.py`.
- [ ] **Step 4:** `pnpm console:check`. Expected: pass.
- [ ] **Step 5:** Commit `feat: the Migration Center lists every Coolify app`.

### Task 11: One move

**Files:** Create `move-screen.tsx`, `move-steps.tsx`, `switch-dialog.tsx`, `comparison.tsx` in the plugin; the move opens at `/admin/migrations?run=<id>`, for which `src/app/(console)/admin/[section]/page.tsx` and the type of `admin_sections` in `src/plugins/registry.ts` pass `searchParams` on, as other places do. Test `move.test.tsx`, `e2e/migrations.spec.ts`.

- [ ] **Step 1: Failing tests:** the six steps with the present one marked for screen readers too; only actions from `can` are buttons, others give their `whyNot`; the trial warns first: "The trial uses the app's real keys. Opening it may send mail or charge something."; the switch dialog says how long the site is offline, asks for the name and, if needed, "I switched off automatic deployment in Coolify"; roll back says "Changes made since the switch are lost."; finish says that roll back ends; the page reads again every 2 seconds while a step runs and stops when hidden or done; a lost connection keeps what is shown and says so; the comparison marks differences in words, not by colour alone.
- [ ] **Step 2:** Run it. Expected: fail. **Step 3:** Implement. The log uses the new log view if it is on `main` by then, else a plain one.
- [ ] **Step 4:** `pnpm console:check`, then the browser test: one app from plan to finish, one failed switch that goes back, at 375 px and on a desktop, light and dark, by keyboard, with the accessibility check of `quality.spec.ts`. Expected: pass.
- [ ] **Step 5:** Commit `feat: a move from plan to finish in the panel`.

### Task 12: Together, and written down

**Files:** Create `e2e-real/migrations.spec.ts`. Modify `e2e-real/fake-docker.py`, `docs/OPERATIONS.md`, `docs/architecture/roadmap.md`, `CLAUDE.md`, `apps/console/README.md`, `.torsor/` (a new decision for the root helper). Remove `scripts/nginx-repoint.sh` only if the helper does all it did; otherwise keep it as the way by hand.

- [ ] **Step 1:** Real-backend test with the pretend Docker and the real helper on a temporary folder: a whole move, then one whose new app doesn't answer. Watch it fail, make it pass.
- [ ] **Step 2:** `docs/OPERATIONS.md`: installing and removing the helper, what to do when a run says the old app didn't come back, where backups are, and that the `harbor-shop` trial from before needs a backup and a new trial.
- [ ] **Step 3:** All checks: `.venv/bin/ruff check .`; the full `.venv/bin/python -m pytest -q`; `pnpm console:check`; `pnpm web:check`; `pnpm --dir apps/console test:e2e`; `pnpm --dir apps/console test:real`. Expected: all pass, with the numbers in the report.
- [ ] **Step 4:** Look at both screens in Chrome with sample data.
- [ ] **Step 5:** Commit `docs: running the Migration Center`.
- [ ] **Step 6:** Fresh review of the whole branch, with the root program and the switch looked at first.

## After this plan, each with the owner's yes

1. A pull request, its merge and a deployment.
2. Installing the helper on the server.
3. `harbor.example`: backup, trial, switch, watch.
4. One app with a database.
