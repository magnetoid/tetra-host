# Stage 4c: Databases and Templates

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps are test first: write the named tests, watch them fail, implement, watch them pass, commit.

**Goal:** In `apps/console`, a project's databases have their own page with connection details, backups and restore; "+ New" adds a database or an app from a template into the project and environment it was opened from; any service can be moved to another environment or removed; and none of this sends people to the classic dashboard any more.

**Architecture:** The backend endpoints exist (`/databases/*`, `/apps/catalog`, `/apps/install`, `/apps/{project}` start/stop/restart/remove, `/teams/{team}/apps/{app_id}/move`). What's missing comes first: the owner and admin check and audit events on their writes, a reference from a project's service to its database, a project's backup schedule in one answer, and Move with its check of variables. A service's own page gets a new fixed place, `service_pages`, so later plugins (Storage, Hugging Face) can add pages the same way.

**Tech Stack:** FastAPI, async SQLAlchemy, Next.js 16, React 19, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-15-project-first-console-design.md`, "Order of work" item 4, and stage 4c in `docs/superpowers/plans/2026-12-16-console-stage-4a-domains.md`.

## Global Constraints

- Every new query is limited to the team; another team gets 404, with a test.
- Writes on databases, templates and services need an owner or admin (`require_team_manager`); members read. Each write is recorded with `app/services/audit.py` `record()`: targets are names, never passwords or connection strings.
- Connection details (user, password, address) are fetched only when someone asks for them, are never in a list or the activity log, and the screen hides the password until "Show".
- Deleting a database and restoring a backup ask for the database's name. Removing a service asks for its name.
- Nothing is deleted in bulk. Removing an imported or template app keeps its volumes unless "Also delete its data" is ticked.
- New columns in an Alembic migration, not the startup ALTERs. Every new `/api/v1` route is sorted in `tests/test_plugin_guards.py`; after the manifest changes run `UPDATE_SNAPSHOTS=1 pytest tests/test_plugin_manifests.py tests/test_openapi_snapshot.py`.
- No file outside `apps/console/src/plugins/` imports a plugin, and no plugin imports another. Nothing is imported from `apps/web`. The sample backend answers every new endpoint the same way (CLAUDE.md).
- Every new dashboard action has a `tetra` command (`tetra db …`, `tetra apps …`, `tetra project move`).
- Interface text: plain words, sentence case, no em dashes.
- No push, deploy or change on a server. Only one `pytest` at a time.

## Review Focus

1. Docker doesn't answer: the project's Overview and the database page still open, states say "Unknown", and connection details still come from the panel.
2. A backup or restore is already running when another is asked for: the second is refused with a sentence, not queued twice.
3. A template app whose name is taken by another team: the refusal doesn't say who has it.
4. Moving a service out of an environment that other services refer to by `${{service.field}}`: refused, with the list of variables to change.
5. The Databases or Templates plugin switched off while a project has such services: the services still show on Overview, without their page or actions, and "+ New" no longer offers them.

## Tasks

### 1. Owners and admins change, and it is recorded
Add `Depends(require_team_manager)` to every POST, PATCH and DELETE under `/databases` and to `/apps/install`, `/apps/{project}/start|stop|restart` and `DELETE /apps/{project}`. Record `database.create|update|delete|start|stop|restart|backup|restore|backup_delete|link` (target: the database's name) and `app.install|start|stop|restart|remove` (target: the app's name; details: the template).
Tests `tests/test_service_roles.py`: a member gets 403 on each write and 200 on the reads; owner, admin and platform admin pass; `test_events_name_no_secret` (a created database's password is in no event).

### 2. A service knows its page
`ServiceOut` gains `ref: str`: the database's id for a database, the stack name for an app. `EnvironmentOut` in the console's project answer gains `id` (the environment's id), so forms can place new services. Contract `apps/console/src/contract/projects.ts`: `Service.ref`, `Environment.id`.
Tests in `tests/test_console_projects.py`: `test_database_service_has_its_id`, `test_environment_has_its_id`.

### 3. A project's backups in one answer
In `app/modules/databases/service.py`: `async def schedule_for_environment(session, tenant_id, environment_id) -> BackupSchedule` (`time: "HH:MM"`, `days: int`, `databases: list[{id, name, last_backup_at, last_status}]`; the time and days of the first database, or the defaults `03:00` and `7`) and `async def set_schedule_for_environment(session, tenant_id, environment_id, *, time: str, days: int) -> BackupSchedule`, which sets `backup_cron` to `"M H * * *"` and `backup_keep` to `days` on every database there that supports backups. Days between 1 and 90.
Routes `GET|PATCH /databases/schedule?environment_id=`, declared before `/databases/{database_id}` so "schedule" isn't read as an id (PATCH for owners and admins, recorded as `database.schedule`). `BackupsSection` in the console uses them instead of the console's settings endpoint, and says "No database in this environment yet." when there is none.
Tests `tests/test_database_schedule.py`: `test_defaults_without_databases`, `test_sets_every_database_in_the_environment`, `test_redis_without_backups_is_skipped`, `test_days_out_of_range_is_422`, `test_other_team_environment_is_404`.

### 4. Move a service
`ConsoleService.move_service(slug, env, service_id, *, to_environment_id) -> view.ServiceOut` and `POST /console/projects/{slug}/services/{service_id}/move` (owners and admins). Before moving, `references_across(service, to_env) -> list[str]` lists every variable, in the service's environment, that refers to the service or that the service holds referring to another one there (`${{name.field}}`, ADR 0019), as `"app KEY"`. If any, 409 with `{"variables": [...]}` and "Change these variables first: they only work inside one environment." Otherwise it calls `WorkspaceService.move_app`. The target may be in another project of the team. A preview environment can't be a target.
Tests `tests/test_service_move.py`: `test_moves_a_database_and_its_record`, `test_moves_to_another_project`, `test_refuses_with_references_listed` (Review Focus 4), `test_preview_is_not_a_target`, `test_other_team_target_is_404`.

### 5. Remove a service
`ConsoleService.remove_service(slug, env, service_id, *, confirm: str, data: bool) -> None` and `DELETE /console/projects/{slug}/services/{service_id}?confirm=<name>&data=0|1` (owners and admins). `confirm` must equal the service's name, else 422 "Type the name of the service to remove it.". A database goes through `DatabasesService.delete_for_tenant` (its backups go too, which the screen says), an imported or template app through `AppsService.remove_for_tenant(volumes=data)`, an app from Git through `remove_app_data` after stopping it. The service leaves the index, and Delete project then works when nothing is left.
Tests `tests/test_service_remove.py`: `test_wrong_name_is_refused`, `test_template_app_keeps_volumes_unless_asked`, `test_database_takes_its_backups`, `test_git_app_is_stopped_and_forgotten`, `test_project_can_be_deleted_afterwards`, `test_member_gets_403`.

### 6. A place for a service's own page
`Contributes` gains `service_pages`. An item's segment is the address part: `Item("databases.databases", "Database", 10)` answers `/projects/{project}/databases/{id}`. Manifest rules: a `service_pages` segment can't equal a project tab's. `apps/console/src/plugins/registry.ts` gains `service_pages?: Record<string, ComponentType<ServicePageProps>>` with `ServicePageProps = ProjectScreenProps & { id: string }`, and the route `app/(console)/projects/[project]/[tab]/[id]/page.tsx` renders the matching one, or the not-found page. The services list links each service whose kind has a page (`databases` for `database`); others stay plain rows. Off plugin: no link (Review Focus 5).
Tests: `tests/test_plugin_manifests.py` `test_service_page_segment_is_not_a_tab`; `registry.test.ts` `service_page_is_found_by_segment`; `overview-screen` test `database_row_links_only_when_plugin_is_on`.

### 7. The database page
`apps/console/src/plugins/databases/database-page.tsx` (`service_pages["databases.databases"]`), from `GET /databases/{id}`:
- Header: name, engine and version, state, Start, Stop, Restart.
- Connection: "Show connection details" fetches `/databases/{id}/connection`; the password is masked with Show and Copy; an internal address for apps of the project, the note that it isn't reachable from the internet.
- Use in an app: picks an app of the environment and calls `/databases/{id}/link`, which writes its variables; says the app needs a new deployment.
- Backups: list with time, size, state; Back up now; Restore (asks for the name, says what is replaced); Delete a backup. A running backup or restore shows as such and disables the buttons; a second request answers 409 with "A backup or restore is already running." (Review Focus 2).
- Danger zone: Remove, through Task 5, with the note that its backups go too.
Tests `database-page.test.tsx`: connection details not in the first answer, password masked, restore asks for the name, buttons off while running, Docker unknown shows "Unknown" (Review Focus 1). Backend `tests/test_databases.py` `test_second_backup_while_running_is_409`.

### 8. "+ New": database and app from a template
`plugins/databases/new-database.tsx` replaces the `later()` item: project and environment (preselected when opened from one, chosen otherwise, preview excluded), name (3 to 32), engine and version from `/databases/engines`; created with `environment_id`; on success it opens the database's page.
`plugins/templates/new-from-template.tsx`: search and categories over `/apps/catalog`, a card per template with logo and description; then name and optional address; installed with `/apps/install` and `environment_id`; it then opens the project's Overview. A taken name says "The name '…' is taken. Choose another name." (Review Focus 3, already true in `ensure_stack_name_free`; test it through the route).
Tests: `new-database.test.tsx` (preselection, preview excluded, name rules), `new-from-template.test.tsx` (search, taken name shown as sent by the backend); backend `tests/test_apps.py` `test_install_into_environment_records_the_service`, `test_taken_name_does_not_name_the_team`.

### 9. Moving and removing in the console
Project settings, General: "Move a service": service, target project and environment; a 409 shows the variables to change with a link to Variables. Each service row's menu on Overview: Start, Stop, Restart (Template and imported apps through `/apps/{project}/…`, databases through `/databases/{id}/…`), and Remove (asks for the name; for template and imported apps the box "Also delete its data", off by default).
Tests: `general-section.test.tsx` `move_lists_blocking_variables`; `overview-screen.test.tsx` `remove_asks_for_the_name`, `data_box_only_for_template_and_imported_apps`.

### 10. Sample data, CLI and the classic leaves
`src/sample/backend.ts` and a new `src/sample/databases.ts` answer every endpoint above: the four engines, one database per engine across two projects, one failed backup, a backup running, 12 templates in four categories. `tetra project move <project> <service> --to <project>/<env>`, `tetra project rm-service <project> <service> [--data]`, `tetra db schedule <project>/<env> --time HH:MM --days N`; `tetra db` and `tetra apps` keep working.
`src/lib/classic.ts`: `databases`, `apps`, `dashboard`, `deploys` and `logs` leave `SCREENS`; their old addresses redirect: `/databases/:id` to the project's database page when the backend knows it (a small server route `/go/database/:id` that looks it up), `/apps` to "+ New", `/dashboard` to `/projects`, `/deploys/:path*` and `/logs/:path*` to `/projects`.
Tests: `backend.test.ts` for the new sample answers; `classic.test.ts` `databases_and_apps_are_no_longer_classic`, `old_database_address_finds_its_page`; `tests/test_cli.py` for the three commands.

### 11. The whole way through
`apps/console/e2e/databases.spec.ts` on sample data: add a database from a project, show its connection details, back it up, restore it, move it to staging, remove it; install a template, stop and start it, remove it keeping its data. `apps/console/e2e-real/databases.spec.ts` against the backend with the fake Docker: add a Postgres to a project, its page opens, a backup is listed, Delete project refuses until it is removed. Switching Databases off removes the page link, the "+ New" item and the Backups section, and switching it on brings them back (Review Focus 5).
Then the full backend suite, `ruff check .`, `pnpm console:check` and `pnpm --dir apps/console test:real`.

## Before it goes live

- `docs/OPERATIONS.md`: where databases and templates are in the new console, and that the old addresses redirect.
- Deployed backend first, then both consoles with `scripts/deploy.sh`. The owner sorts the services in the shared "Databases" project with Move a service.

## Not in this part

Suggestions for sorting existing services (which app refers to which database), database metrics, connection pooling, templates with settings to fill in before installing, and volumes of Git apps.
