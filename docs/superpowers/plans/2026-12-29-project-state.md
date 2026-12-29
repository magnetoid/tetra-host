# Project State Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The project page, Projects, the map, the CLI and AI apps all say the same about how a project is, and nobody has to leave the project to restart an app, apply variables or see what it uses.

**Architecture:** `app/modules/console/state.py` is the only place that turns Docker's words and the deployments into a state, what a service is busy with and its problems. `ConsoleService` hands that out in the project's details, the projects list and the map. A keyed hash on `deployments` says whether saved variables differ from what the live version got. The use card is the Usage plugin's.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, Alembic, Docker Compose, Next.js console, argparse CLI.

**Spec:** `docs/superpowers/specs/2026-12-29-project-state-design.md`

## Global Constraints

- Python 3.11, SQLite 3.26, Docker 26. No new dependency. New column through Alembic: `0033_variables_seen`, parent `0032_app_volumes`.
- Every query is by team. What is asked for the whole server is used only for the team's own services.
- `state` of a service stays `running | stopped | unknown`, of a project `live | stopped | unknown | empty`. `everRan`, `liveSince`, `deploying`, `crashing` stay in the answers. The map's `problems` keep `service`, `what`, `deployment`, all texts.
- Interface words: sentence case, no em dashes, "team" and "account". Times in UTC, "29 Dec, 14:05".
- Exact texts: `Keeps crashing` · `Stands still since its backup` · `Didn't answer after it went live` · `Couldn't get the code` · `Build failed` · `Didn't start` · `Couldn't go live` · `Deployment failed` · `Rollback failed` · `A variable couldn't be filled in` · `Interrupted by a restart of the panel` · `The version from 20 Dec still runs` · `Nothing is live yet` · `Can't be checked now` · `Being restored` · `Starting` · `Deploying now` · `No app here yet` · `Live. A new version is on its way` · `Deploying the first version` · `Your changes wait. The app gets them with its next deployment, not with a restart.` · `The preview gets changes with its next deployment.`
- The real backend and `apps/console/src/sample` answer the same. No file outside `src/plugins/` imports a plugin, and no plugin another.
- Variables of an app never reach a log, an answer or the database in the clear.

## What the plan decides beyond the spec

- **Up to two problems.** A service has `problems`: how it is now (crashes, stands still, a part) and the deployment that failed. So "Stopped. Build failed 29 Dec, 14:05" needs no field of its own.
- **Why a step failed** is kept in the step itself, `{"name": "code", "state": "failed", "why": "variables" | "restart"}`. Rows from before have no `why` and keep their old words.
- **"Nothing was ever live"** comes from the deployments (`liveSince` is null for an app), not from `everRan`, which is always true for previews.
- **A part** is a service of a stack. It runs when one of its containers does. Containers of `docker compose run` don't count.
- **The question about parts** is one `docker ps --all`, asked only when a listed stack has more than one word in its status, and given up after the same 5 seconds as the list of stacks.
- **Apply changes** passes the live version's commit; the server takes that version's port. The answer about variables has `applies`: the commit, or empty when only Deploy brings the changes.

## Review Focus

- A stack where every container ended well, one ended badly while the rest runs, or one restarts while the rest runs. (Task 2)
- Docker silent in either of the two questions: the page opens, no failure is lost, nothing is called stopped. (Tasks 2, 3)
- A Stop pressed in the second before a new version takes over, and one pressed while a deployment only waits. (Task 6)
- A panel with another `APP_SECRET`: nobody is told that changes wait, and no deployment starts with empty values. (Task 7)
- A project without an app, with only databases, with a preview open, and a member who looks. (Tasks 5, 10)

---

## Part 1: how it is

### Task 1: What Docker knows of the parts, and who is busy

**Files:** Modify `app/services/docker_engine.py`, `app/services/app_turns.py`, `app/modules/deploys/steps.py`, `app/modules/deploys/work.py`, `app/modules/deploys/recovery.py`. Test `tests/test_docker_engine.py`, `tests/test_deploy_steps.py`.

**Interfaces:** Produces `StackPart(stack: str, name: str, state: str, exit_code: int | None)`; `DockerEngine.parts_of_stacks() -> dict[str, list[StackPart]]`; `app_turns.is_being_restored(stack) -> bool`; `StepLog.fail(why: str = "")`.

- [ ] Tests: a `docker ps` answer with an exited (0), an exited (137), a restarting container and one of `compose run` gives three parts with `exit_code` 0, 137, None; two containers of one service are two entries. `fail("variables")` writes `why`; a variable that names a missing service ends with step `code`, `why` `variables`; recovery writes `why` `restart`.
- [ ] See them fail, implement, see them pass, commit `feat: what the parts of an app are doing`.

### Task 2: One rule

**Files:** Create `app/modules/console/state.py`. Test `tests/test_console_state.py`.

**Interfaces:** Produces
`judge(said: str | None, parts: Sequence[StackPart], *, pausing: bool, busy: str | None, failed: Failed | None, live: datetime | None) -> Judged`;
`Failed(id: str, what: str, at: datetime, took_over: bool)`; `Judged(state, busy, crashing, problems: tuple[Problem, ...])`; `Problem(what: str, at: datetime | None, deployment: str, still: datetime | None)`;
`words_for(steps, kind) -> str`; `mixed(said: str | None) -> bool`.

- [ ] One parametrised test with a case for each row of the spec's table and each bullet under it; run it, see it fail, implement, see it pass, commit `feat: one rule for how a service is`.

### Task 3: The panel answers with it

**Files:** Modify `app/modules/console/{service,view,map}.py`, `tests/snapshots/openapi_routes.json` only if a route changed. Test `tests/test_console_projects.py`, `tests/test_console_map.py`, `tests/test_console_state.py`.

**Interfaces:** `ServiceOut.busy`, `ServiceOut.problems: list[ServiceProblemOut(what, at, deployment, still)]`; `ProjectSummaryOut.busy`, `.problems: list[ProjectProblemOut(service, kind, ref, main, what, at, deployment, still)]`; `PartOut.state` also `finished`, `crashing`, `failed`.

- [ ] Tests: `exited(1), running(9)` with a finished part is `running` with no problem in details and Projects, with a failed one `running` with "mailer stopped with an error"; a second app's failed build and a crashing database are in Projects; a build that failed 40 days ago is too; a cancelled deployment doesn't hide the failure on the map; Docker silent keeps the failure; the plugin Databases off leaves its problems out; another team's stack with the same mix is never named; one question about parts at most, none without a mix.
- [ ] See them fail, implement, see them pass, commit `feat: projects, the list and the map say the same`.

### Task 4: CLI and AI tools

**Files:** Modify `tetra_cli/commands/projects.py`, `tetra_cli/output.py` if a helper is shared. Test `tests/test_cli_projects.py` (or the file that covers `project show`).

- [ ] Tests: `project show`, `service` and `map` print "Build failed 29 Dec, 14:05. The version from 20 Dec still runs" and "Keeps crashing", also for a database; an answer without the new fields (an older panel) prints as today. Implement, commit `feat(cli): say how each service is`.

### Task 5: Console

**Files:** Modify `src/contract/projects.ts`, `src/components/project/{service-state.ts,service-group.tsx,app-header.tsx,project-header.tsx,status-dot.tsx}`, `src/plugins/core/{overview-screen,map-screen,map-card,live-version,project-list,app-parts}.tsx`, `src/plugins/core/platform/account-page.tsx`, `src/plugins/databases/database-page.tsx`, `src/sample/*`. Create `src/components/project/project-line.tsx`. Tests beside each.

**Interfaces:** `toneOf(service): "ok" | "off" | "live" | "err"`, `labelOf(service): string[]` (its sentences), `linkOf(problem, service)`; `<ProjectLine project>`.

- [ ] Tests for each row of the table in `service-state.test.ts`; the row's dot and words, the line for: live, crashing, nothing live yet, on its way, first version, staging, no app, one problem, more problems, Docker silent; Projects with a second app that failed; the account page without links; the database's page saying "Keeps crashing". Implement, commit `feat(console): a failure is told everywhere, and a line says how the project is`.

## Part 2: buttons and variables

### Task 6: Buttons that are refused, and waited for

**Files:** Modify `app/modules/apps/service.py`, `app/services/app_turns.py`, `app/modules/deploys/taking_over.py`. Test `tests/test_app_buttons.py`.

- [ ] Tests: start, stop and restart answer 409 "shop is being deployed. Try again when that is done." while a deployment waits, builds and takes over, asked again after the button's own lock is taken; a removed app's old row doesn't count; a Stop that is still working is waited for before `up`, without volumes and for a preview. Implement, commit `fix: a button never meets a deployment`.

### Task 7: What the live version got

**Files:** Create `alembic/versions/0033_variables_seen.py`, `app/modules/deploys/variables_seen.py`. Modify `app/models/deployment.py`, `app/modules/deploys/{variables,work,service}.py`, `app/services/secrets.py`. Test `tests/test_variables_seen.py`, the migration test.

**Interfaces:** `Deployment.variables_seen: dict | None`; `seen(env, for_build) -> dict[str, str]` with `key`, `app`, `build`; `compare(saved, now) -> bool | None`; `can_read(token) -> bool`; `AppVariables.unreadable() -> list[str]`; `Waiting(changes: bool | None, applies: str, unreadable: list[str])`; `waiting(session, tenant_id, project) -> Waiting`.

- [ ] Tests: set, deleted, taken back, a database's new password, only the mark for the build changed, a rollback, a version from before, another secret, an unreadable variable (named; a deployment fails before the build), a changed repository, a live version without a commit, a preview; nothing readable in the column. Implement, commit `feat: the panel knows whether variables wait`.

### Task 8: Going back with the old variables

**Files:** Modify `app/modules/deploys/taking_over.py`, `app/services/docker_engine.py` (`StackContainer.env`, without the image's own). Test `tests/test_deploy_volumes.py`.

- [ ] Tests: the version put back has the variables it had and keeps its hashes; after a restart of the panel with the old container gone it gets the newest ones, the log says so and its hashes are made again; no value is in the log. Implement, commit `fix: the old version comes back with its own variables`.

### Task 9: Asking for it

**Files:** Modify `app/modules/console/{view,app_page}.py`, `app/modules/deploys/api.py` (`GET /deploys/{project}/env/waiting`, sorted in `tests/test_plugin_guards.py`, OpenAPI snapshot), `tetra_cli/{client,commands/deploys,tools/apps}.py`. Tests in the matching files.

**Interfaces:** `VariablesOut.waiting: bool | None`, `.applies: str`, `.unreadable: list[str]`; `AppDetailOut.waiting: bool | None`; `EnvWaitingOut(waiting, applies, unreadable)`.

- [ ] Tests, implement, commit `feat: say that variables wait, in the panel, the CLI and to AI apps`.

### Task 10: Console

**Files:** Modify `src/components/project/{service-menu,app-header}.tsx`, `src/plugins/core/{map-menu,variables-editor,app-overview-screen,overview-screen}.tsx`, `src/lib/capabilities.ts`, `src/sample/*`. Create `src/components/project/stop-question.tsx`, `src/plugins/core/apply-changes.tsx`.

**Interfaces:** `actionsFor(service, {preview, mayChange}): ("deploy" | "restart" | "stop" | "start" | "remove")[]`.

- [ ] Tests for `actionsFor` over every state, a member, a preview, never live, a deployment that waits; the question before Stop with its three texts; the Variables tab for `true`, `false`, `null`, unreadable, preview, no commit. Implement, commit `feat(console): restart and stop any app, and apply variables`.

## Part 3: use and small things

### Task 11: What it uses

**Files:** Modify `app/plugins.py` (`Contributes.use_cards`, allowed in lasting environments), `app/modules/billing/{plugin,measured,api}.py`, manifests snapshot, `apps/console/src/plugins/{registry.ts,usage/*}`, `src/plugins/core/{overview-screen,app-overview-screen}.tsx`, `src/sample/usage.ts`. Test `tests/test_usage_card.py` and beside each component.

**Interfaces:** `GET /api/v1/console/projects/{slug}/cards/usage?env=&app= -> UseCardOut(services: list[ServiceUseOut], total: UseOut | None)`.

- [ ] Tests: only the services the list shows, in this environment; unknown is null; plugin off is 404 and no card; staging and a project with only a database have the card, a preview doesn't; another team is 404. Implement, commit `feat: what each service uses, in its project`.

### Task 12: Small things

**Files:** `src/plugins/{analytics/visitors-card,core/logs-card,uptime/uptime-card,databases/backup-list,mail/mail-services,mail/mail-records}.tsx`, `src/components/project/{project-header,app-header}.tsx`, `app/modules/analytics/api.py` (the card names its app). Tests beside each.

- [ ] One test for each point of "Small things" in the spec, implement, commit `feat(console): cards say which app, and messages lead somewhere`.

### Task 13: Together

- [ ] `docs/OPERATIONS.md`, `apps/console/README.md` and `.torsor` where they describe states, buttons or variables. A job on a real Docker in the existing workflow: a helper that ends, a restart that keeps the old variable, Apply changes that brings the new one.
- [ ] Whole backend suite, `ruff`, `pnpm console:check`, end to end tests, a look in the browser with sample data: wide, phone, dark, keyboard.
- [ ] Independent review of the branch; fix what is Critical or Important with a test that failed first.
