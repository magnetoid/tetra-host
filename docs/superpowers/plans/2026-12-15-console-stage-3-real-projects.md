# Stage 3: projects on real data

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps are test first: write the named tests, watch them fail, implement, watch them pass, commit.

**Goal:** Projects, Overview, Deployments, Logs, Variables and Settings in `apps/console` work against the real backend.

**Architecture:** The backend learns what the screens must show (steps, names, kinds, health checks, app settings) and serves it to the console from a new core module, `app/modules/console/`, under `/api/v1/console/...`, in the shapes of `apps/console/src/contract/projects.ts`. Domain logic stays in `app/modules/deploys/` and `app/modules/workspaces/`, so the command line tool uses the same services.

**Tech Stack:** FastAPI, async SQLAlchemy, Alembic, Next.js 16, React 19, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-15-project-first-console-design.md`

## Global Constraints

- Every new query is limited to the team; another team gets 404, with a test.
- Nothing invented: what the backend doesn't know is empty, `null` or `unknown`.
- Imported and template apps answer 409 to deploy, redeploy, push hooks, previews and rollback, whichever way they are called.
- New columns in an Alembic migration (`0010`), not in the startup ALTERs.
- No file outside `apps/console/src/plugins/` imports a plugin. Nothing is imported from `apps/web`.
- Interface text: plain words, sentence case, no em dashes.
- Secret values never leave the backend and never reach a log.
- No push, deploy or change on a server.

## Review Focus

1. A panel restart in the middle of a deployment: it must not stay "building" for good, nor block the next one.
2. Two pushes close together: the second waits for the first, and neither breaks the other.
3. A repository whose `folder` setting points outside it, also through a symbolic link: refused.
4. Docker can't be asked: the screens still open and say the state isn't known.
5. Values with `$`, quotes, `=` or line breaks in variables: they reach the app unchanged.

## Tasks

### 1. Refuse Git for apps that didn't come from Git
Create `app/services/app_origin.py`: `async app_origin(session, tenant_id, project) -> "git" | "imported" | "template" | None` and `async require_git_app(...)` (raises `DockerEngineError` 409 "Deploying from Git isn't available for this app."). Origin comes from the app's deployments: `builder == "import"`, `builder == "app"`, else one with a `git_url`. None is refused as well. Used by redeploy, rollback, preview and hook creation in `app/modules/deploys/service.py`.
Tests `tests/test_app_origin.py`: each origin; all four ways in answer 409; the push webhook answers 409; a Git app still works; another team's app is not found.

### 2. Store what a deployment is and what happened
Migration `0010_deployment_details`: on `deployments` `kind` (deployment, rollback, made_live), `commit_message`, `commit_author`, `started_by`, `steps` (JSON), `live_at`, `removed_at`; on `environments` `main_app_id`; new table `app_settings` (team, project, repository, branch, folder, build_command, start_command, health_path, health_seconds).
`app/modules/deploys/steps.py`: `StepLog` with `start(name)`, `finish()`, `fail()`; steps `code, build, health, live`, rollbacks only the last two.
`Builder.build_from_git(..., commit="", folder="", build_command="", start_command="", on_step=None)`; `BuildResult` gains `message`, `author`. `compose_for_image` escapes `$`.
One deployment of an app at a time (a lock per app). At startup, deployments left running become failed: "The panel restarted during this deployment."
Tests: `tests/test_deployment_details.py`, additions to `tests/test_builder.py`, `tests/test_deploy_env.py`.

### 3. Health check before going live
`app/services/health.py`: `wait_until_healthy(probe, path, port, seconds)`. `DockerEngine.container_address(project) -> (running, ip)`. The new version runs as stack `{project}_next`, without public routing, until it answers; then the app is replaced. 200 to 399 counts as an answer; with no path, an accepted connection on the port. It fails at once when the container stops, with its last output in the log. The helper stack is always removed.
Tests `tests/test_health_check.py`: replaces only after the answer; keeps the old one otherwise; stopped container; helper removed on success, failure and crash; rollback is checked too.

### 4. Redeploy, make live and app settings
`app/modules/deploys/app_settings.py`: `AppSettingsService.get/update` with defaults from the newest Git deployment; updating Git also updates the app's push hook. `DeploysService.redeploy_for_tenant(..., commit, kind, started_by)`, `make_live(...)`.
Routes `POST /deploys/{project}/redeploy`, `GET|PATCH /deploys/{project}/settings`; `GET /deploys` takes `project`, `environment`, `since` and a working `limit`. CLI: `tetra deploys redeploy|settings`, `deploys list --app --limit`. MCP: `redeploy_app` (write, confirmed).
Tests `tests/test_app_settings.py`, `tests/test_deploys_list.py`, CLI and MCP tests.

### 5. The index: previews, removed apps, main app
A preview follows its app's project, and empty preview environments go away. A removed app stays gone: removal marks its deployments `removed_at`, and an app with a successful deployment but no app record is not listed. A failed first deployment stays listed. Main app: `environments.main_app_id`, else the first app created there.
Tests in `tests/test_workspaces.py`.

### 6. Endpoints for the console
New core module `app/modules/console/` (`routes.py`, `service.py`, `view.py`, `plugin.py`): projects list, create, detail, delete; deployments list and detail, cancel, rollback; deploy, make-live; logs; variables; settings (general, git, build, health-check). The list leaves logs out. Sorted in `tests/test_plugin_guards.py`; OpenAPI snapshot updated.
Tests `tests/test_console_projects.py`: shapes, roles, another team gets 404 on every route, Docker unavailable, project with previews can't be deleted.

### 7. The console reads them
`NotBuiltError` only for what stage 4 brings (plugin cards, cron jobs, alerts, backups). State `unknown`. The chosen deployment is read on its own. Deleting twice with Enter, and a deployment that disappeared, behave.

### 8. Logs and Variables screens
`src/plugins/core/logs-screen.tsx`, `logs-view.tsx`, `variables-screen.tsx`, `variables-editor.tsx`, `src/lib/parse-variables.ts`; the same endpoints in the sample.

### 9. Project from Git
`src/plugins/core/new-project-screen.tsx`, from the home page and from inside a project.

### 10. Both halves together
`e2e-real/projects.spec.ts` with a real Git repository and a stand-in for `docker`: create, build, broken version never goes live, roll back, variables, logs, another team sees nothing. Docs and one fresh review.

## Not in this stage

Moving or removing a service from the new console, the activity log, and everything plugins show (stage 4).
