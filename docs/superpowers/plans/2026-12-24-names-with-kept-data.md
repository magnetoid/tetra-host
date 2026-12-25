# Names with kept data Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An app that was removed without its data keeps its name for its team, the project shows that its data is there, and an owner or admin can delete it.

**Architecture:** A new table, `kept_data`, holds one row for each removed app whose volumes are still on the server. `app/services/kept_data.py` writes, finds and deletes these, and every way of making a stack asks it, beside `stack_owner`, whether a name is free. The console's project answer lists the rows of the open environment.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic; Next.js 16, React 19; argparse. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-24-service-pages-design.md`, "Removing an app and keeping its data" and Order, 1.

## Global Constraints

- Another team is only told `The name '{name}' is taken. Choose another name.` It never learns who has it or why.
- The same team is told: `The data of a removed app is kept under '{name}'. Delete that data first, or choose another name.`
- "Install again" isn't part of this plan. The row says: `The panel can't put the app back yet.`
- Deleting kept data: owners and admins (`WorkspaceService.ensure_can_write`), behind `ENABLE_PROVIDER_ACTIONS`, with the name typed, and written to the audit log as `app.data_delete`.
- When Docker can't say whether volumes are left, the name is kept. Never the other way round.
- `stack_owner` keeps its meaning, who runs a stack now, because the visitor counter and the routes of own domains use it.
- Interface text: plain words, sentence case, no em dashes, "team" and never "tenant".
- Tests replace Docker, apart from `tests/test_real_docker.py`, which runs on GitHub.
- Work on a new branch `kept-names`, cut from `backups`, because it needs `app/services/removals.py` and migration `0021_backups`. No push without the owner's yes. Its pull request comes after the one for backups is merged.

## Review Focus

1. An app removed before this was deployed has volumes and no row: a template installed under that name is refused, not given them. (Task 2)
2. A template that fails to start leaves volumes with passwords nobody has: they go, so that a second try works. (Task 2)
3. A preview whose name is somebody's kept name: refused, because removing a preview deletes its volumes. (Task 2)
4. Volumes of an imported app have no Compose label, so `down --volumes` passes over them: "Also delete its data" must delete them too. (Task 1)
5. A project or environment is deleted while it holds kept data: refused, or nobody could find that data again. (Task 3)

---

### Task 1: Remember what is left, and really delete what should go

**Files:** Create `app/models/kept_data.py`, `app/services/kept_data.py`, `alembic/versions/0022_kept_data.py`. Modify `app/models/__init__.py`, `app/services/docker_engine.py` (`remove_stack`), `app/modules/apps/service.py` (`remove_for_tenant`). Test `tests/test_kept_data.py`, `tests/test_docker_engine.py`.

**Interfaces, produces:**
- `KeptData(id, tenant_id, stack, environment_id, volumes: list[str] as JSON, removed_at)`, table `kept_data`, `stack` unique.
- `DockerEngine.stack_volumes(project: str) -> list[str]`: names from `docker volume ls --filter label=com.docker.compose.project={project} --format {{.Name}}` together with the volumes in `stack_mounts`, sorted, each once.
- `DockerEngine.existing_volumes(names: list[str]) -> list[str]`: those that `docker volume ls` still has.
- `DockerEngine.remove_volumes(names: list[str]) -> list[str]`: removes each, gives back those that are still there.
- `kept_data.keep(session, tenant_id, stack, environment_id, volumes) -> KeptData`, `kept_data.owner(session, stack) -> str | None`.

- [ ] **Step 1: Write the failing tests**
  - `test_removing_without_data_keeps_the_name`: remove an app whose stack has volume `app-writer_data`; one `KeptData` row with that team, stack, environment and `["app-writer_data"]`.
  - `test_nothing_left_keeps_nothing`: no volumes, no row.
  - `test_silent_docker_keeps_the_name`: `existing_volumes` raises after the removal; the row holds the names read before it.
  - `test_with_its_data_an_imported_volume_goes_too`: a volume that only `stack_mounts` names gets `volume rm`; no row; `data_is_gone` was told.
  - `test_a_volume_that_stays_is_still_listed`: `volume rm` fails; the row holds that volume, `data_is_gone` was not told.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_kept_data.py`. Expected: they fail, there is no `kept_data`.
- [ ] **Step 3: Implement.** `remove_for_tenant` finds the environment through `WorkspaceApp` (after `WorkspaceService.sync` if the app isn't indexed), reads `stack_volumes` before `remove_stack`, then either `remove_volumes` or `existing_volumes`, and calls `keep` when any are left. `remove_stack` no longer looks for unnamed volumes itself when its caller passes them on; previews and health check copies go on using it as today. The migration makes the table only when a panel that started earlier hasn't.
- [ ] **Step 4: Run** the new file, `tests/test_docker_engine.py`, `tests/test_apps_api.py` and `tests/test_console_projects.py`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: the panel remembers data that a removed app leaves`

### Task 2: Nobody gets a name that has data

**Files:** Modify `app/services/stack_names.py`, `app/services/placement.py`, `app/modules/importers/service.py` (`_ensure_free`), `app/modules/console/service.py` (`_free_name`), `app/modules/deploys/service.py` (`deploy_preview_for_tenant`), `app/modules/apps/service.py` (install). Test `tests/test_kept_data.py`, `tests/test_importer_service.py`, `tests/test_console_pushes.py`.

**Interfaces:**
- Consumes `kept_data.owner`, `DockerEngine.stack_volumes`, `DockerEngine.remove_volumes`.
- Produces `stack_names.name_holder(session, project) -> str | None`: `stack_owner`, else the team of the kept data.

- [ ] **Step 1: Write the failing tests.** For a name that team A keeps:
  - Team B installs a template, deploys from Git, imports: 409, the first message of Global Constraints, and no Docker call that starts anything.
  - Team A does the same: 409, the second message.
  - `_free_name("shop")` gives `shop-2`.
  - A push that would make the preview `shop-git-main` while that name is kept: refused, no `PreviewEnv` row. A preview that exists is refreshed as before.
  - No row, but `stack_volumes` finds `shop_data`: a template named `shop` is refused with the first message, for every team.
  - `deploy_public_stack` fails during an install: `remove_stack(project, volumes=True)` ran, the place in the plan is free, a second try works.
  - `stack_owner` still gives `None` for a kept name.
- [ ] **Step 2: Run** the three files. Expected: the new tests fail with 200 or 202 instead of 409.
- [ ] **Step 3: Implement.** Managed databases need nothing: their stacks are named by a random id (`tdb-…`). Add a test that says so: creating a database called `shop` while `shop` is kept works.
- [ ] **Step 4: Run** the three files and `tests/test_apps_api.py`. Expected: all pass.
- [ ] **Step 5: Commit** `fix: another team can't get the data of a removed app by its name`

### Task 3: See it and delete it

**Files:** Modify `app/modules/console/{view,service,routes}.py`, `app/modules/workspaces/service.py`, `tests/test_plugin_guards.py`, the OpenAPI snapshot, `tetra_cli/{client,cli}.py`, `apps/console/src/contract/projects.ts`, `apps/console/src/sample/{store,backend}.ts`, `apps/console/src/plugins/core/overview-screen.tsx`. Create `apps/console/src/plugins/core/kept-data.tsx`. Test `tests/test_console_projects.py`, `tests/test_cli.py`, `apps/console/src/plugins/core/kept-data.test.tsx`, `apps/console/src/sample/backend.test.ts`.

**Interfaces, produces:**
- `KeptDataOut(id: str, name: str, removed_at: datetime)`; `ProjectDetailOut.kept_data: list[KeptDataOut]` for the open environment.
- `DELETE /api/v1/console/projects/{slug}/kept-data/{id}?confirm={name}`: 204. Wrong name 422 `Type the name of the app to delete its data.` Another team's or project's 404 `Kept data not found.` Volumes that stay 502 `Some of the data couldn't be deleted. Try again.`, and the row stays with what is left.
- CLI: `tetra project show` lists them under "Removed, data kept"; `tetra project delete-data SLUG NAME [--env] --yes`.

- [ ] **Step 1: Write the failing tests** for each answer above, for a member (403), and for `data_is_gone` being told, which also deletes the app's backups on this server. Deleting a project or environment with kept data: 409, and `left` holds `{name} (its kept data)`.
- [ ] **Step 2: Run** them. Expected: they fail with 404 or a missing `keptData`.
- [ ] **Step 3: Implement the backend and the CLI**, then `UPDATE_SNAPSHOTS=1 .venv/bin/python -m pytest tests/test_openapi_snapshot.py`. The deletion holds `one_at_a_time(stack)`.
- [ ] **Step 4: Implement the console.** A group "Removed, its data is kept" at the end of Services: name, the day it was removed, `The panel can't put the app back yet.`, and "Delete the data" with the name typed, for owners and admins. The dialog: `The data of {name} is deleted, and its backups on this server. Those off the server stay until their date. This can't be undone.` The remove dialog of a template or imported app says without the checkbox: `Its data stays on the server and is listed on Overview.`
- [ ] **Step 5: Run** the named backend tests, `.venv/bin/ruff check .`, and in `apps/console` `pnpm -s typecheck`, `pnpm -s lint`, `pnpm -s vitest run --maxWorkers=2`. Expected: all pass.
- [ ] **Step 6: Commit** `feat: a project shows the data of removed apps, and it can be deleted`

### Task 4: Proof with a real Docker, and the words

**Files:** Modify `tests/test_real_docker.py`, `apps/console/e2e-real/fake-docker.py`, `apps/console/e2e-real/projects.spec.ts`, `docs/OPERATIONS.md`, `CLAUDE.md`.

- [ ] **Step 1:** In `tests/test_real_docker.py`: install a template with a volume, write a file, remove the app without its data. The volume is there and the name is refused to a second team. Delete the data: the volume is gone and the second team gets an empty app under that name. The same for a volume made with `docker volume create`, as an import does.
- [ ] **Step 2:** In the browser with the real backend: remove an app and keep its data, see the row, delete the data, the row is gone. `fake-docker.py` answers `volume ls` and `volume rm`.
- [ ] **Step 3:** Write in `docs/OPERATIONS.md` what is kept and how to find a volume by hand. In `CLAUDE.md`, one sentence beside "stack names are unique across tenants".
- [ ] **Step 4: Run** the whole backend suite and the browser file. Expected: all pass. The Docker tests run on GitHub, so say that they haven't run until they have.
- [ ] **Step 5: Commit** `test: kept data with a real Docker`
