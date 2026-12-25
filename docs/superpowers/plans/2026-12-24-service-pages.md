# Service pages Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each app of a project gets a page with its own tabs, and the project's first page lists its services and how each is doing.

**Architecture:** Manifests get three new places, `app_tabs`, `app_settings` and `app_cards`. The console gets addresses under `/projects/{project}/apps/{app}/` that draw them inside a new `AppFrame`, and the screens that exist move there nearly unchanged, because they take `app` already. Old addresses look up the app and lead to the new ones.

**Tech Stack:** FastAPI, SQLAlchemy; Next.js 16, React 19, Tailwind; argparse. No new dependencies, no migration.

**Spec:** `docs/superpowers/specs/2026-12-24-service-pages-design.md`, "What people see" and "Step 1: the pages".

## Global Constraints

- Tabs of a project, in this order: Overview, Activity, Analytics, DNS, Mail, Storage, Security, Settings. Its Settings: General, Backups (the daily plan), Database backups, Uptime, Cron jobs, AI access.
- Tabs of an app, in this order: Overview, Deployments (from Git only), Logs, Domains, Variables, Settings. Its Settings: Git, Build, Health check (from Git only), Volumes, Backups, Remove.
- A tab that makes no sense for an app isn't shown. Its address says how the app was added (`OriginNote`).
- An app's address always names the app, the main one too. `?env=` is left out for production, as today.
- A database keeps its page. A project with one app looks like any other.
- An app of another team, project or environment: `App not found.` with the way back to the project.
- No file outside `apps/console/src/plugins/` imports a plugin. The sample backend and the real one change together.
- The classic dashboard doesn't change. Nothing about a running app changes.
- Interface text: plain words, sentence case, no em dashes, "team" and never "tenant".
- Before writing Next code, read the page about it in `node_modules/next/dist/docs/`.
- Work on a new branch `service-pages`, cut from `kept-names`. No push without the owner's yes.

## Review Focus

1. An old link with `?env=staging&app=api&id=d12` opens the same deployment of the same app, and one to a project without an app opens Overview, not an error. (Task 4)
2. Switching the environment on an app's page, where the app has another name or doesn't exist, opens that environment's Overview. (Task 3)
3. Docker doesn't answer: the project and the app open, and states say Unknown. (Task 2, 5)
4. A member sees every tab but no Restart, Remove or "+ New service". (Task 5, 6)
5. An app whose first deployment failed: its page opens, says that nothing is live, and leads to the log. (Task 5)

---

### Task 1: The new places in the manifests

**Files:** Modify `app/plugins.py`, `app/modules/core/{plugin,routes}.py`, `app/modules/{domains,backups,errors}/plugin.py`, `apps/console/src/contract/plugins.ts`, `apps/console/src/plugins/registry.ts`, `apps/console/src/lib/open-screen.ts`, the manifest and OpenAPI snapshots. Test `tests/test_plugin_manifests.py`, `apps/console/src/lib/capabilities.test.ts`.

**Interfaces, produces:**
- `Contributes.app_tabs`, `app_settings`, `app_cards: tuple[Item, ...]`; the same three in `PLACES`.
- Items: `app_tabs` = `core.overview` 10, `core.deployments` 20 (`for_git_apps`), `core.logs` 30, `domains.domains` 40, `core.variables` 50, `core.settings` 60. `app_settings` = `core.git` 20, `core.build` 30, `core.health-check` 40 (all three `for_git_apps`), `core.volumes` 45, `backups.backups` 50, `core.remove` 90. `app_cards` = `errors.errors` 30.
- `AppScreenProps = ProjectScreenProps & { app: string; service: Service }`, the props of the three places. `app_tabs` also get `cards`.
- `problems()` refuses a project tab or service page with the segment `apps`.

In this task the old items stay beside the new ones, so that the console works after every commit. Task 4 takes them away.

- [ ] **Step 1: Write the failing tests:** the ids and order above, `for_git_apps` in both places, and `x.apps is at the address of the apps' own pages` from `problems()`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_plugin_manifests.py`. Expected: fail, no `app_tabs`.
- [ ] **Step 3: Implement**, then `UPDATE_SNAPSHOTS=1 .venv/bin/python -m pytest tests/test_plugin_manifests.py tests/test_openapi_snapshot.py`. An item and its screen are added together, because one without a screen is reported as an error. This task adds those whose screens exist: `core.deployments`, `core.variables`, `domains.domains`, `core.git`, `core.build`, `core.health-check` and `core.volumes`. The others come with `core.settings` (Task 3), `core.logs` (Task 4), `core.overview` and `errors.errors` (Task 5), `backups.backups` and `core.remove` (Task 6), each in its place in the order above; the tests of the order grow with them.
- [ ] **Step 4: Run** the same tests, and `pnpm -s typecheck` and `pnpm -s vitest run src/lib` in `apps/console`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: plugins can add to the page of an app`

### Task 2: What an app's page needs to know

**Files:** Modify `app/modules/console/{view,service,routes}.py`, `app/modules/errors/api.py`, `tests/test_plugin_guards.py`, the OpenAPI snapshot, `apps/console/src/contract/projects.ts`, `apps/console/src/sample/{backend,store}.ts`, `tetra_cli/{client,cli,mcp}.py`. Test `tests/test_console_projects.py`, `tests/test_console_errors.py`, `tests/test_cli.py`, `apps/console/src/sample/backend.test.ts`.

**Interfaces, produces:**
- `ServiceOut.deploying: bool` and `ServiceOut.live_since: datetime | None` (false and null for databases).
- `GET /api/v1/console/projects/{slug}/apps/{app}?env=` gives `AppDetailOut(service: ServiceOut, live: DeploymentOut | None, parts: list[PartOut], parts_note: str)`, where `PartOut(name: str, image: str, state: "running" | "stopped" | "unknown")`, sorted by name. `parts` comes from `DockerEngine.stack_ps`. Docker silent: no parts, note `The server couldn't be asked for the parts just now.` Never ran: no parts, no note.
- `GET …/cards/errors` takes `app`, as `…/logs` does. Without it, the main app.
- CLI `tetra project service SLUG NAME [--env]`, for a database what `tetra db show` says. Agents' tool `get_project_service`, which only looks.

- [ ] **Step 1: Write the failing tests:** two apps of which one is deploying; an imported app with three parts, one stopped; silent Docker; never ran; an app of another team, another project and another environment (404 `App not found.`); errors of the second app; the sample backend answers the same shapes. An image is given without a password in its address (`user:secret@registry/x` is `registry/x`).
- [ ] **Step 2: Run** them. Expected: 404 and missing fields.
- [ ] **Step 3: Implement.** `deploying` and `live_since` for all services come from one query of `Deployment`, not one for each app.
- [ ] **Step 4: Run** the four Python files, `tests/test_plugin_guards.py`, `tests/test_openapi_snapshot.py`, ruff, and `pnpm -s vitest run src/sample`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: the panel tells what an app is made of and how it is doing`

### Task 3: The page around an app

**Files:** Create `apps/console/src/app/(console)/projects/[project]/apps/[app]/page.tsx`, `…/[app]/[tab]/page.tsx`, `…/[app]/settings/[section]/page.tsx`, `apps/console/src/components/project/app-frame.tsx`, `app-header.tsx`, `app-frame.test.tsx`, `apps/console/src/lib/find-project.ts`. Modify `project-frame.tsx` (its `find` moves to `find-project.ts`), `lib/project-link.ts`, `settings-home.tsx`, `core/index.ts`. Test also `lib/project-link.test.ts`.

**Interfaces, produces:**
- `appLink(project: string, app: string, tab: string, { env, id, level }?: { env?: string; id?: string; level?: "error" }): string`, such as `/projects/shop/apps/api/deployments?env=staging&id=d1`. Name and project are encoded.
- `findProject(slug, env)`, today's `find`.
- `<AppFrame slug app tab section? search>{(props: AppScreenProps, capabilities) => …}</AppFrame>`.
- `AppSettingsHome` for `core.settings`: to the first section that fits the app, `git` or `volumes`.

- [ ] **Step 1: Write the failing tests** with the sample data:
  - `appLink` as above, and with an app called `a b`.
  - The header: the project's name as a link to its Overview, the app's name as the `h1`, its state, Visit site when it has an address, Deploy for an app from Git, tabs in the order of Global Constraints.
  - A template has no Deployments tab; its address shows `Installed from a template.` An imported one has no Git, Build or Health check.
  - The environment menu leads to `/projects/{project}/overview?env=…`.
  - An unknown app: `App not found.` and a link to the project. An unknown environment and project as today.
  - `/projects/x/apps/api` leads to the app's first tab, which is Overview from Task 5 on.
  - A plugin that is off: its tab is gone and its address says so.
- [ ] **Step 2: Run** `pnpm -s vitest run src/components/project src/lib/project-link.test.ts`. Expected: fail, no `appLink`.
- [ ] **Step 3: Implement.** The title is `{app}, {tab} | {project} | Tetra`. On a phone the header wraps as the project's does.
- [ ] **Step 4: Run** the same and `pnpm -s typecheck`. Expected: pass.
- [ ] **Step 5: Commit** `feat(console): an app has a page of its own`

### Task 4: Move the screens, and lead old links there

**Files:** Create `apps/console/src/lib/old-app-address.ts` and its test, `apps/console/src/plugins/core/app-logs-screen.tsx`. Modify `app/modules/{core,domains}/plugin.py` and the snapshots, `[tab]/page.tsx`, `settings/[section]/page.tsx`, `go/app/[name]/[[...rest]]/page.tsx`, `project-frame.tsx`, `project-header.tsx` (both without the app picker), `lib/moved.ts`, every caller of `projectLink` with `deployments`, `variables`, `domains`, `activity` with an app, or `settings/{git,build,health-check,volumes}`, `project-domains.tsx` (no app picker), `project-activity-screen.tsx` (changes only), `app/modules/dns/uses.py:48`. Test the unit tests beside each.

**Interfaces, produces:**
- `oldAppAddress(path: string, project: ProjectDetail, search: Record<string, string | undefined>): string | null`, called by the two project pages before they draw.

| Old | New, of the app in `?app=`, else of the main app |
|---|---|
| `deployments?id=` | `deployments?id=` |
| `variables`, `domains` | the same |
| `activity` with `app` or `level`, and `logs` | `logs`, with `level` |
| `activity`, `activity?view=changes` | stays: the project's changes |
| `settings/{git,build,health-check,volumes}` | the same section |
| `settings/backups` | stays: the project's plan |

  No app in the environment: the project's Overview. An app that no longer exists: `App not found.`, not the main app. `?env=` always goes along.

- [ ] **Step 1: Write the failing tests:** each row of the table with and without `app` and `env`; no app; a removed app; `go/app/{name}/{deployments,env,metrics}`; the project's tabs are exactly those of Global Constraints; the address a domain gives for an app in `tests/test_console_dns.py` is `/projects/shop/apps/web/domains`.
- [ ] **Step 2: Run** them. Expected: fail.
- [ ] **Step 3: Implement.** Take `core.deployments`, `core.variables` and `domains.domains` out of `project_tabs`, and `core.git`, `core.build`, `core.health-check` and `core.volumes` out of `project_settings`; write the snapshots again. The "Database backups" and "Backups" of the project stay. The card with the newest log lines stays on the project's Overview, about the main app, and leads to that app's Logs.
- [ ] **Step 4: Check** that nothing leads to an old address: `grep -rnE 'projectLink\([^)]*"(deployments|variables|domains|settings/(git|build|health-check|volumes))' apps/console/src --include='*.tsx' --include='*.ts'`. Expected: only tests of `oldAppAddress`, if any.
- [ ] **Step 5: Run** all of `pnpm -s typecheck`, `pnpm -s lint`, `pnpm -s vitest run --maxWorkers=2`, and `tests/test_plugin_manifests.py tests/test_openapi_snapshot.py tests/test_console_dns.py`. Expected: all pass.
- [ ] **Step 6: Commit** `feat(console): deployments, logs, domains and variables are on the app's page`

### Task 5: Overview of a project and of an app

**Files:** Create `apps/console/src/plugins/core/app-overview-screen.tsx`, `app-parts.tsx`, `live-version.tsx`, `apps/console/src/components/project/app-cards.tsx`, and tests beside them. Modify `overview-screen.tsx`, `components/project/service-group.tsx`, `service-menu.tsx`, `add-app.tsx`, `components/shell/new-menu.tsx`, `project-header.tsx`, `plugins/errors/{index.ts,errors-card.tsx}`, `app/modules/errors/plugin.py`.

**Interfaces, produces:**
- `Item.in_project: str = ""` in the manifests: what a `new_items` item is called inside a project. Empty: it isn't offered there. `core.project` "App from Git", `templates.template` "App from a template", `databases.database` "Database"; `domains.domain` and `mail.mailbox` stay empty.
- `NewMenu` inside a project is labelled `+ New service` and offers only items with `in_project`, under that name. Outside it doesn't change. `/new/{project,template,database}?project=&env=` shows the place as text instead of asking for it.
- `ServiceMenu` gains `deploy: { path: string } | null` for an app from Git.

- [ ] **Step 1: Write the failing tests:**
  - Project: every app and database with state, how it came, address and link to its page; `Deploying now` or `Live since 12 Dec` in the row; "+ New service" in the header and in an empty project, not for a member or in a preview; no Live card and no version history; plugin groups and cards as today.
  - App: what is live, `Nothing is live yet` with a link to the last deployment, the last 30 days, the parts with state (one part: no list), the errors of this app and not of the main one. Restart, Start and Stop where the menu has them today.
  - A preview of an app says what a preview says today and offers Make live.
- [ ] **Step 2: Run** `pnpm -s vitest run src/plugins/core src/plugins/errors src/components`. Expected: fail.
- [ ] **Step 3: Implement.** `Live`, `VersionHistory` and the "Deploying now" line move without a change of looks. `errors.errors` leaves `overview_cards`. New rows and lists use `rows-arrive`.
- [ ] **Step 4: Run** the same, `pnpm -s typecheck`, `pnpm -s lint`, and the manifest tests. Expected: all pass.
- [ ] **Step 5: Commit** `feat(console): a project opens with its services, an app with its own overview`

### Task 6: Backups and Remove in an app's settings

**Files:** Create `apps/console/src/plugins/backups/app-backups.tsx`, `apps/console/src/plugins/core/remove-section.tsx`, `apps/console/src/components/project/remove-service.tsx` (the dialog out of `service-menu.tsx`), and tests beside them. Modify `plugins/backups/{index.ts,backups-section.tsx}`, `core/index.ts`, `general-section.tsx`.

- [ ] **Step 1: Write the failing tests:** an app's Backups list only its items and its history, with "Back up now" and restore; the project's show the plan and one row for each app that leads to that app's Backups. Remove asks for the name, offers "Also delete its data" for a template or import, and opens the project's Overview afterwards. A member sees no Remove section content other than `Only owners and admins can remove an app.` In General, "Main app" says `Visit site and the newest log lines on Overview are about this app.`
- [ ] **Step 2: Run** them. Expected: fail.
- [ ] **Step 3: Implement.** The endpoints stay: `/backups?environment_id=`, `/backups/history?environment_id=&item=`. The app's part is chosen from `apps` by name.
- [ ] **Step 4: Run** the vitest suite, typecheck and lint. Expected: all pass.
- [ ] **Step 5: Commit** `feat(console): an app's backups and its removal are in its settings`

### Task 7: The whole of it in a browser, and the words

**Files:** Modify `apps/console/e2e/{quality,flows,logs,backups,shell,motion}.spec.ts`, `apps/console/e2e-real/{projects,backups,domains,classic}.spec.ts`, `apps/console/README.md`, `CLAUDE.md`, `docs/OPERATIONS.md`, `src/app/docs` where it names a tab. Create `.torsor/architecture/decisions/0024-every-service-has-its-own-page.md` in the form of 0023.

- [ ] **Step 1:** In `SCREENS` of `quality.spec.ts`: an app's Overview, Deployments, Logs, Domains, Variables, Settings with Git, Backups and Remove, a template's Overview with parts, and the project's Overview. They run in light and dark, on a phone's width, and with axe.
- [ ] **Step 2:** With the real backend: a project with two apps and a database; add the third service from "+ New service"; go through every tab by keyboard; open an old link to a deployment and to variables and arrive at the right app.
- [ ] **Step 3: Run** with the scratchpad's `guarded.sh`: `pnpm exec playwright test`, then `--config playwright.real.config.ts`. Expected: all pass. Then the whole backend suite, ruff, and `pnpm console:check`.
- [ ] **Step 4:** Look at the project, an app from Git, a template and an empty project in the preview, on a wide and a narrow window.
- [ ] **Step 5: Commit** `test(console): service pages in a browser` and `docs: every service has its own page`
