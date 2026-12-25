# A project as a map: implementation plan, step 1

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Overview opens as a map: every service a card with its state, its data and arrows to what it uses, places shared by the team, and each service's pages in a panel beside it.

**Architecture:** The backend answers `GET …/map` with what the project's details lack and keeps places in `map_places`. The console draws it with React Flow, loaded only there, in the core plugin. The panel shows the services' existing screens, made on the server.

**Tech stack:** FastAPI, async SQLAlchemy, Alembic; Next.js 16, React 19, Vitest, Playwright. One new dependency: `@xyflow/react` 13.1.0 (MIT), in `apps/console`.

**Spec:** `docs/superpowers/specs/2026-12-25-project-map-design.md`, step 1 only. Steps 2 to 4 get their own plans.

**Starts from** `origin/main` once `sign-in-limits` (migration `0023_totp_last_step`) is merged. Branch `project-map`. It takes migration `0024` and ADR `0025`; the AI apps' sign-in then takes the next ones.

## Global constraints

- No answer holds a variable's value. Names only.
- Another team gets 404. Members look; owners and admins move cards (`WorkspaceService.ensure_can_write`).
- At most 500 places an environment. `x` and `y` are whole numbers from -100000 to 100000. Card keys are at most 200 characters.
- Card 260 wide; 96 high, 32 more for each strip of data. At least 40 between cards. Grid 20. Zoom 0.25 to 1.5; fitting never goes above 1.
- Saved 500 ms after a card is let go, only the cards that moved. Looks again every 3 seconds while something is deploying, every 30 otherwise, only while the window is visible.
- Interface text: plain words, sentence case, no em dashes, "team" and never "tenant". Client components import no server ones. No file outside `apps/console/src/plugins` imports a plugin.
- The sample backend answers what the real one does. Every new `/api/v1` route is sorted in `tests/test_plugin_guards.py`; snapshots with `UPDATE_SNAPSHOTS=1`.
- Tests call no provider. Tests don't import `tests.conftest`.
- Read `apps/console/node_modules/next/dist/docs/` before writing `next/dynamic` code.

The map's files lie flat in `src/plugins/core/`: lint refuses value imports that start with `../` in a plugin's subfolder.

## Review focus

- Docker is silent: the map still shows every card ("Unknown"), without data, and says so once.
- The map looks again while somebody drags a card or types in the panel: neither the card nor the text is lost.
- Two people move different cards at the same moment: both places are kept.
- Escape in a dialog or menu opened from the panel closes only that, not the panel.
- An app is removed or moved elsewhere while its panel is open: the panel says "This service is no longer here" and the map stays.

## Files

| File | For |
|---|---|
| `app/models/map_place.py`, `alembic/versions/0024_map_places.py` | places |
| `app/modules/console/map.py` | reading and saving the map |
| `apps/console/src/contract/map.ts` | the shapes |
| `apps/console/src/lib/panel-address.ts` | addresses of the panel, pure; used by components and plugins |
| `apps/console/src/plugins/core/map-arrange.ts` | where cards go, pure |
| `…/core/map-screen.tsx` | server: reads, puts cards together |
| `…/core/{project-map,map-card,map-tools,map-activity}.tsx` | client: the map |
| `…/core/map-panel.tsx` | client: the frame of the panel |
| `apps/console/src/components/project/service-panel.tsx` | server: a service's screens for the panel |

---

### Task 1: What the map asks for

**Files:** create the model, the migration, `app/modules/console/map.py`; modify `app/models/__init__.py`, `app/modules/console/{routes,service,view}.py`, `app/services/docker_engine.py`, `app/modules/workspaces/service.py`; test `tests/test_console_map.py`, `tests/test_plugin_guards.py`.

**Produces:**
- `MapPlace(id, tenant_id, environment_id, card, x, y)`, unique on `environment_id, card`, no foreign keys.
- `GET /console/projects/{slug}/map?env=` → `MapOut {problems: [{service, what, deployment}], data: [{service, names}], dataNote, arrows: [{source, target, variables}], places: [{card, x, y}]}`. `service`, `source` and `target` are ids of services that the project's details show, so never a database whose plugin is off; a service's card key is `service:{id}`.
- `PUT …/map/places` with `{places: [{card, x, y}]}` → 204. `DELETE …/map/places` → 204.
- `ServiceOut.crashing: bool` (`"restarting"` in Docker's word for the stack).
- `DockerEngine.mounted_volumes() -> dict[str, list[str]]`: stack → volumes.
- `forget_places(session, environment_ids: list[str])`.

- [ ] **Step 1: Failing tests**, with the `shop` fixture as in `tests/test_console_volumes.py`:
  - `test_arrows_come_from_references`: `DATABASE_URL=${{main-db.url}}` and `DB_HOST=${{main-db.host}}` make one arrow with `["DATABASE_URL", "DB_HOST"]`; a copied connection string makes none; a reference to a name that isn't there makes none.
  - `test_no_value_leaves_the_server`: a secret variable `x-${{main-db.password}}-hush`; `hush` and `${{` are not in the answer's text.
  - `test_what_failed`, parametrized by the failed step of the newest deployment: `code` → "Couldn't get the code", `build` → "Build failed", `health` → "Didn't start", `live` → "Couldn't go live", none marked → "Deployment failed", each with the deployment's id. A later good deployment, a cancelled one or one under way: no problem.
  - `test_a_plugin_that_is_off`: with Databases off there is no arrow to its database and no data of it; saving places then keeps the database's own, which is there again when the plugin is on.
  - `test_a_crashing_app`: Docker says `restarting(1)` → `crashing` is true in the project's details. `/map` doesn't ask for states again, so it isn't among the problems.
  - `test_data_of_each_service`: one question to Docker for the whole environment. `shop_uploads` is shown as `uploads`; host paths and other teams' volumes never appear; a name of 64 hex digits is "Unnamed data".
  - `test_a_silent_docker`: 200, `data` empty, `dataNote` "The server couldn't be asked about data just now.".
  - `test_places_are_shared_and_apart_for_each_environment`; `test_saving_some_places_keeps_the_others`; `test_two_savers_at_once` (two sessions, same new card: no error, one row).
  - `test_who_may`: member reads 200, saves and tidies 403; another team 404 for all three.
  - `test_places_are_checked`: 501 places, `x` 100001, a key of 201 characters or one that is neither `service:…` nor `{plugin}.{item}:{name}` → 422. A `service:` key of another environment is left out silently.
  - `test_places_go_with_their_environment`: deleting an environment, a project, and an empty preview leaves no rows.
- [ ] **Step 2:** `.venv/bin/python -m pytest -q tests/test_console_map.py`. Expected: 404 from the missing routes.
- [ ] **Step 3: Implement.** `ConsoleService` hands over to `map.py`, which takes the service. Volumes: `docker ps -a --no-trunc --format` with the compose project label and `{{.Mounts}}`, under `LIST_STACKS_SECONDS`, keeping only names without `/`. Arrows reuse `find_references(decrypt(...))` and share the reading with `_references_across`. A preview has no arrows. Saving: `INSERT`, and on `IntegrityError` inside `begin_nested()` an `UPDATE`; it also drops places of services without a `WorkspaceApp` row in the environment. `0024_map_places` has `down_revision = "0023_totp_last_step"`; like `0022_kept_data` it does nothing when the table exists. `tests/test_alembic.py` passes.
- [ ] **Step 4:** Tests pass with `tests/test_console_projects.py tests/test_console_app_page.py tests/test_plugin_guards.py tests/test_openapi_snapshot.py`; `ruff check .` clean. Commit `feat(console): what a project's map is made of`.

### Task 2: The command line and AI apps

**Files:** modify `tetra_cli/{client,cli,mcp}.py`; test the files that test `project security` today.

**Produces:** `client.project_map(project, env="production") -> {"services", "problems", "data", "dataNote", "arrows"}` (two requests, without places); `tetra project map SLUG [--env ENV]`; the tool `project_map` (`write: False`).

- [ ] **Step 1: Failing tests.** `test_project_map_prints_cards_and_arrows` expects, exactly:

```
website  app, live
    problem: Build failed
    data: uploads
    uses main-db (DATABASE_URL)
main-db  Postgres 17, running
```

  and `test_project_map_tool_only_looks`: it works without `--allow-writes`, and its schema has `project` and `environment`.
- [ ] **Step 2:** Run them. Expected: unknown command `map`.
- [ ] **Step 3:** Implement beside `project_security`. "live", "deploying", "stopped", "not live yet" and "unknown" as in the list of services.
- [ ] **Step 4:** Tests pass. Commit `feat(cli): a project's map in the command line and for AI apps`.

### Task 3: The sample, the shapes and what plugins say

**Files:** create `src/contract/map.ts`; modify `src/contract/projects.ts` (`crashing`), `src/sample/{backend,store,hard-case}.ts`, `src/plugins/registry.ts`, `src/lib/open-screen.ts`, `src/components/project/{plugin-services,service-group,service-state}.*`, the `overview_services` of `mail`, `domains`, `storage`; test `src/sample/backend.test.ts`, `src/plugins/registry.test.ts`.

**Produces:**
- `ProjectMapData`, the shape of `MapOut`.
- `ServiceSource<T> = { path: (project: ProjectDetail) => string; rows: (data: T, project: ProjectDetail) => ServiceRow[]; none: (project: ProjectDetail) => ReactNode; onMap: boolean }`. `Screens.overview_services` holds these instead of components. `onMap` is true for mail and storage, false for DNS.
- `serviceSources(capabilities) -> { item, source }[]` in `open-screen.ts`; `openScreen` no longer takes `overview_services`.
- `pluginCards(capabilities, project) -> Promise<(ServiceRow & {id, title})[] | null>[]` in `components/project/plugin-services.tsx`: the rows of the sources with `onMap`, one promise for each, null when it can't be read. The project's `[tab]/page.tsx` passes them to the screen as `pluginCards`, because core reading the registry would be an import cycle.
- `labelOf(service)` moves from `overview-screen.tsx` to `service-state.ts`; a crashing service is "Keeps crashing" there, and `isWell` is false.

- [ ] **Step 1: Failing tests.** Sample: harbor-cafe's map has the arrow `web` → `database` with `["DATABASE_URL"]`; places saved are read back, apart for each environment; a member gets 403. `hard-case` gets 100 more services and one failed build. Registry: every `overview_services` item has `path`, `rows` and `none`.
- [ ] **Step 2:** `pnpm -s vitest run --maxWorkers=2 src/sample/backend.test.ts src/plugins/registry.test.ts`. Expected: 404 and missing `path`.
- [ ] **Step 3:** Implement. `AllPluginServices` draws the list from the sources, unchanged for people: today's overview, mail, storage and DNS tests pass without edits.
- [ ] **Step 4:** Tests, `pnpm -s typecheck`, `pnpm -s lint`. Commit `refactor(console): plugins say what their services are, not how they look`.

### Task 4: Where cards go

**Files:** create `src/plugins/core/map-arrange.ts`, `src/lib/panel-address.ts` and their tests.

**Produces:**
- `type Box = { id: string; x: number; y: number; width: number; height: number }`
- `arrange(cards: {id, height}[], arrows: {source, target}[]) -> Map<string, {x, y}>`: column 0 for what uses something or nothing uses, the next for what is used, by longest way, columns 380 apart, in the given order from the top. More than 8 in a column goes on in another beside it. Loops end.
- `place(cards, arrows, saved: Map<string, {x, y}>) -> Box[]`: without saved places `arrange`; otherwise saved ones stay and each new card gets the nearest free spot on the grid below what it belongs beside, sorted in reading order (`y`, then `x`).
- `nearest(from: Box, boxes: Box[], way: "left" | "right" | "up" | "down") -> Box | null`
- `panelAddress(href: string, project: string) -> string | null`: `/projects/shop/apps/web/settings/git?env=staging&id=3` → `/projects/shop/overview?env=staging&open=app%3Aweb&tab=settings%2Fgit&id=3`; `/projects/shop/databases/7` → `open=database%3A7`; anything else, another project, or another origin → `null`. `pageAddress(search, project) -> string` is the way back.

- [ ] **Step 1: Failing tests**, one for each sentence above, plus: 150 cards with random arrows and half of them saved have no two boxes closer than 40, unless both were saved so, in under 100 ms; `pageAddress(panelAddress(x)) === x` for app tabs, settings sections, database pages, names with spaces and `ä`, and with `level=error`.
- [ ] **Step 2:** Run them. Expected: modules not found.
- [ ] **Step 3:** Implement without React.
- [ ] **Step 4:** Tests pass. Commit `feat(console): places for the cards of a map`.

### Task 5: The map

**Files:** create `src/plugins/core/{map-screen,project-map,map-card,map-tools}.tsx` and tests; modify `package.json`, `overview-screen.tsx`, `overview-screen.test.tsx`, the project's `[tab]/page.tsx`, `src/components/shell/page-header.tsx`, `src/components/project/{service-menu,use-refresh-while}.*`, `src/components/shell/new-menu.tsx`; create `src/lib/overview-view.ts`, `e2e/map.spec.ts`; add the map to `SCREENS` in `e2e/quality.spec.ts`.

**Consumes:** Tasks 3 and 4.

**Produces:** `overviewView(asked, cookie, userAgent) -> "map" | "list"`: `?view=` first, then the cookie `tetra-overview`, then "list" for a phone's browser, else "map".

- [ ] **Step 1: Failing tests.**
  - `overviewView`: each of the four sources, and nonsense in the first two is passed over.
  - `map-screen`: cards for harbor-cafe have name, address, "Live since …" and the menu: Open, Visit, See logs, Deploy, Restart, Start or Stop, Move, Remove, each only where it applies; a failed build reads "Build failed" and links to that deployment's log; a member's menu has Open, Visit and See logs only, and the member can't move cards; mail that can't be read doesn't stop the map; an environment without services shows today's "No app here yet".
  - `map-card`: accessible name "web, app, live since 24 December, uses database"; the state is in words, not only in color.
  - Tests of today that open Overview and mean the list ask for `view=list` and otherwise stay as they are: `overview-screen`, `kept-data` and `storage` (these three also need `cookies` and `headers` in their `next/headers` mock), `e2e/{flows,databases}.spec.ts`, `e2e-real/{databases,projects}.spec.ts`. Find any other with `grep -rn overview e2e e2e-real src --include='*.ts*'`.
  - Browser (`e2e/map.spec.ts`): the arrow is there and names `DATABASE_URL`; drag a card, reload, it is where it was; the same in another browser context; "Tidy up" and then "Undo"; hide the arrows; zoom and fit; right click on a card shows its menu, on the ground "New service" and "Tidy up"; Tab, arrow keys and Enter reach a card and open it; "Move" and arrow keys move one; the switch to the list is remembered; hard-case shows its 102 cards and a drag there keeps under 50 ms a frame at the median; `/projects` loads no file that holds `react-flow`.
- [ ] **Step 2:** Run the unit tests. Expected: modules not found.
- [ ] **Step 3: Implement.**
  - The map is loaded with `next/dynamic` from a client component without server rendering; until then its frame and "Loading" are there. Its frame carries `data-wide`, and `Page` drops its greatest width when it holds one. Height: what is left of the window, at least 480.
  - Cards are our own nodes with a link inside, so React Flow's keyboard handling is off. Its styles come from `base.css`, the rest from our tokens. Its small credit stays.
  - A card being dragged or not saved yet keeps its place through a refresh. A place that couldn't be saved goes back, with the reason in a message.
  - The mail and storage cards come as a promise beside the first data and appear when read; the last ones stay until new ones are there.
  - A new `useRefresh(every: number | null)` waits while the window is hidden and looks at once when it comes back. `useRefreshWhile` and `KeepRefreshing` stay, as thin users of it, for the screens that have them.
  - `ServiceMenu` splits its items off, so the same menu opens at its button and at the pointer. A new service started from the ground's menu gets that place: the spot, the cards that were there and the time are kept in `sessionStorage`, and the first new card within 30 minutes takes it.
  - Kept data and the plugins' cards stay under the map.
- [ ] **Step 4:** Unit tests, typecheck and lint here; the browser tests on GitHub if this computer is busy. Look at it in the browser, light and dark, 1280 and 375. Commit `feat(console): a project as a map`.

### Task 6: The panel and Activity

**Files:** create `src/plugins/core/{map-panel,map-activity}.tsx`, `src/components/project/service-panel.tsx`, tests; modify the project's `[tab]/page.tsx`, the app's `settings/[section]/page.tsx`, `src/components/project/{use-deployment-action.ts,remove-service.tsx}`, `src/plugins/registry.ts` (`panel?: ReactNode` in `ProjectScreenProps`), `e2e/map.spec.ts`.

**Consumes:** `panelAddress`, `pageAddress`.

**Produces:** `ServicePanel({ project, open, tab, searchParams })`, server: the app's tabs or the database's page, by `openScreen`, passed in from the page because a plugin can't reach others. The settings section moves into `AppSettings`, used by both the page and the panel.

- [ ] **Step 1: Failing tests.**
  - `?open=app:web&tab=variables` shows the tabs with Variables current and its screen; `tab=settings/git` the section; bare `tab=settings` the first section that fits the app, without leaving (`AppSettingsHome` would redirect to the page); without `tab` the first one; a tab that a switched-off plugin had, "switched off"; an unknown service "This service is no longer here"; `id` and `level` reach the screen.
  - A click inside on another tab of the same service changes the address to the panel's; with Ctrl or Cmd, a middle click, `target=_blank` or `download` it is left alone; a link elsewhere leaves the map.
  - Deploy, "Build this commit again" and rolling back, from a card or the panel, stay on the map and open the panel at the new deployment's log. From an app's own page they lead where they do today. Removing a service from its panel closes the panel.
  - Escape closes and focus returns to the card; Escape in an open dialog or menu doesn't close the panel.
  - Browser: open by click, deploy from a card and see its log beside the map, Escape, reload with the panel open, a phone's width shows the panel over everything; type a variable's value, wait for a refresh, the text is still there; the card stays in sight; Activity opens, lists the newest changes and closes.
- [ ] **Step 2:** Run them. Expected: missing modules.
- [ ] **Step 3: Implement.** The panel is an `aside` with the service's name, "Open the page" and "Close", 560 wide, at most half the map, everything under 900. Clicks are caught in one place on the `aside`, with `onClickCapture` and `preventDefault` (Next's `Link` goes on its own in the bubbling phase), and rewritten with `panelAddress`. `useDeploymentAction` does the same with its `router.push` when the address it is on is a project's Overview; the links themselves keep leading to the real page. Escape counts only when the key was pressed inside the `aside`'s own DOM or on the map. Activity reads `/console/activity?project=` when it is opened, 10 newest, with the words of `activity-words.ts`.
- [ ] **Step 4:** Tests, typecheck, lint. Commit `feat(console): a service's pages beside the map`.

### Task 7: Words, checks and review

- [ ] `docs/OPERATIONS.md` (the map, places, what makes an arrow), `apps/console/README.md` (sources of `overview_services`, the panel), `CLAUDE.md` (the CLI's `map`, `MapPlace`), `.torsor/architecture/decisions/0025-*.md` (React Flow, places for each environment, why the list stays). Numbers in the plan for the AI apps' sign-in move by one.
- [ ] Whole backend suite and console suite, on GitHub if this computer is busy; both halves together with `pnpm --dir apps/console test:real`.
- [ ] One fresh reviewer for the whole branch, with "Review focus" above; fix what matters, each with a test that failed first.
- [ ] Commit. Push and pull request only when the owner says so.
