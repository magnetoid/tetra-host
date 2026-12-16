# Console stage 1: shell and five screens Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A clickable new console in `apps/console` where the menu, tabs, cards, settings and "+ New" are built from plugin manifests, running on sample data.

**Architecture:** A Next.js app reads one capabilities answer (which plugins are on and what they add) and looks up a screen for each item in a registry. Every read and write goes through one client. In this stage that client talks to an in-memory sample backend that follows the same paths and shapes the real one will get in stages 2 and 3, so screens don't change when real data arrives.

**Tech Stack:** Next.js 16.2.9, React 19.2.4, TypeScript 5, Tailwind 4, Radix primitives (the shadcn/ui set used in `apps/web`), Vitest 3, Playwright with the installed Chrome, axe.

**Spec:** `docs/superpowers/specs/2026-12-15-project-first-console-design.md`
**Layout reference:** `.superpowers/brainstorm/82713-1797311205/content/panel-v1.html` (local, not in git). Open it in a browser. Where it and the spec disagree, the spec wins.

## Global Constraints

- Work on branch `console-v2-design`. Don't touch `app/`, `apps/web` or `scripts/`, and don't deploy anything.
- Nothing in `apps/console` imports from `apps/web`. Copy what is worth keeping.
- Before writing Next code, read the matching guide in `apps/console/node_modules/next/dist/docs/`. This version differs from what you remember.
- The repository is public. Sample data uses invented projects, people and `.example` addresses only.
- Main menu: `Projects`, `Domains`, `Activity`, `Usage`, `Settings`, always in this order.
- Project tabs: `Overview`, `Deployments`, `Logs`, `Analytics`, `Domains`, `Variables`, `Settings`.
- Only `core`, `domains` and `usage` may contribute to `menu`.
- Colours and Geist type come from `apps/web/src/app/globals.css`. Light is the default. Blue marks what is live and the main action; green, amber and red only mark states.
- No all-capital labels, no gradient, no card around everything.
- Works from 375 px wide, by keyboard, with visible focus and reduced motion. WCAG AA contrast.
- Words are plain, in sentence case: "Roll back to this version", not "Promote artifact". Don't use em dashes in interface text.
- `TETRA_SAMPLE_DATA=1` works in development only. A production build or server refuses to run with it.
- Every commit message ends with the attribution line the session gives.

**Not in this stage**, shown as a short "coming later" screen: Logs, Analytics, Variables, both Domains screens, Activity, Usage, Platform admin, Members, the forms behind "+ New". Also later: sign-in, ⌘K search, Move a service, typing a name to delete databases and domains.

## Review Focus

1. A very long project name, commit message or address: it is cut with an ellipsis and the page never scrolls sideways. (Task 12)
2. Many deployments close together: the band stays readable and no block is too thin to click. (Task 7)
3. Deploy pressed twice, or pressed while one is running: exactly one deployment starts and the second press says one is already running. (Tasks 3, 8 and 10)
4. An address for a plugin that was switched off, or a project that doesn't exist: a clear page with a way back, not an error. (Tasks 5 and 8)
5. Switching a plugin fails: the switch returns to its old position and says why. (Task 6)

## File structure

```
apps/console/
  next.config.ts            sample data guard
  e2e/                      Playwright tests
  src/
    app/                    routes only, thin
    contract/               types shared by every screen: plugins.ts, projects.ts
    lib/                    api-server.ts, api-client.ts, capabilities.ts, band.ts, format.ts, theme.ts, cn.ts
    sample/                 manifests.ts, resolve.ts, store.ts, backend.ts
    components/ui/          button, input, switch, select, dropdown-menu, dialog, toaster
    components/shell/       main-menu, account-menu, new-menu, page-header, later, not-available
    components/project/     project-header, project-tabs, environment-switch, app-picker, version-band
    plugins/
      registry.ts           the only file allowed to import plugin folders
      core/                 screens of the core
      {key}/index.ts        screens of one plugin
```

---

### Task 1: App skeleton with a sample data guard

**Files:**
- Create: `apps/console/{package.json,next.config.ts,tsconfig.json,eslint.config.mjs,postcss.config.mjs,vitest.config.ts,vitest.setup.ts,components.json}`, `src/app/{layout.tsx,globals.css,page.tsx}`, `src/lib/{cn.ts,theme.ts,sample-guard.ts}`
- Modify: root `package.json`, `pnpm-lock.yaml`, `.github/workflows/ci.yml`
- Test: `apps/console/src/lib/sample-guard.test.ts`

**Interfaces:**
- Produces: `assertSampleDataAllowed(phase: string, env: Record<string, string | undefined>): void`; `cn(...inputs)`; `applyTheme(theme)`, `normalizeTheme(raw)` and the cookie `tetra-theme`, same as `apps/web`.

- [ ] **Step 1: Check disk space.** Run `df -h ~`. Stop and tell the owner if less than 3 GB is free.
- [ ] **Step 2: Scaffold.** Copy the config files from `apps/web`, changing the name to `console`. Dependencies: `next`, `react`, `react-dom`, `clsx`, `tailwind-merge`, `class-variance-authority`, `sonner`, `@radix-ui/react-{dialog,dropdown-menu,select,slot,switch}`, at the versions in `apps/web`. Dev: the same tools, plus `@playwright/test` and `@axe-core/playwright`. `dev` runs on port 3100. No Font Awesome, no icon library. Remove `apps/web`-only blocks from the copied `globals.css` (landing motion, `tetraPulse`, `card-lift`, sidebar collapsibles).
- [ ] **Step 3: Write the failing test.**

```ts
const on = { TETRA_SAMPLE_DATA: "1" }
it.each(["phase-production-build", "phase-production-server"])("refuses sample data in %s", (phase) => {
  expect(() => assertSampleDataAllowed(phase, on)).toThrow(/TETRA_SAMPLE_DATA/)
})
it("allows it in development", () => {
  expect(() => assertSampleDataAllowed("phase-development-server", on)).not.toThrow()
})
it("does nothing when it is off", () => {
  expect(() => assertSampleDataAllowed("phase-production-build", {})).not.toThrow()
})
```

- [ ] **Step 4: Run it.** `pnpm --dir apps/console test` fails: module not found.
- [ ] **Step 5: Implement** the guard and call it from `next.config.ts`, which exports a function of `phase`. Keep `distDir` from `TETRA_NEXT_DIST_DIR` as `apps/web` does.
- [ ] **Step 6: Root scripts and CI.** Add `console:dev`, `console:build`, `console:test`, `console:check` to the root `package.json`, mirroring `web:*`. Add a CI job `console` that mirrors `web`, with the cache path set to the root `pnpm-lock.yaml`.
- [ ] **Step 7: Verify.** `pnpm install`, then `pnpm console:check` and `pnpm console:build` pass, `TETRA_SAMPLE_DATA=1 pnpm console:build` fails with the guard's message, and `pnpm web:check` still passes.
- [ ] **Step 8: Commit** `feat(console): new app skeleton with a sample data guard`.

### Task 2: Plugin contract, sample manifests and the resolver

**Files:**
- Create: `src/contract/plugins.ts`, `src/sample/manifests.ts`, `src/sample/resolve.ts`
- Test: `src/sample/manifests.test.ts`, `src/sample/resolve.test.ts`

**Interfaces:**
- Produces:

```ts
export const PLACES = ["menu","project_tabs","overview_cards","project_settings","team_settings","admin_sections","new_items"] as const
export type Place = (typeof PLACES)[number]
export type Role = "platform_admin" | "owner" | "admin" | "member"
export type Item = { id: string; label: string; order: number; description?: string; roles?: Role[] }
export type PluginManifest = {
  key: string; version: string; label: string; description: string
  requires: string[]; audience: "team" | "platform_admin"; core: boolean
  contributes: Partial<Record<Place, Item[]>>
}
export type Capabilities = {
  team: { slug: string; name: string }
  person: { name: string; email: string; role: Role }
  items: Record<Place, Item[]>        // sorted, only what is on and allowed for the role
}
export type PluginState = PluginManifest & { enabled: boolean; pauses: string | null }
export const segmentOf = (item: Item) => item.id.slice(item.id.indexOf(".") + 1)

// resolve.ts
export function resolveItems(manifests: PluginManifest[], off: ReadonlySet<string>, role: Role): Record<Place, Item[]>
export function dependentsOf(key: string, manifests: PluginManifest[], off: ReadonlySet<string>): PluginManifest[]
```

Item ids are `{plugin key}.{segment}`. The segment is the address part: `core.deployments` is `/projects/{p}/deployments`.

**Sample manifests.** `pauses` is the sentence shown before switching off.

| Key | Contributes | Requires | Pauses |
|---|---|---|---|
| `core` (core) | menu: projects 10, activity 30, settings 50. Tabs: overview 10, deployments 20, logs 30, variables 60, settings 70. Project settings: general 10, git 20, build 30, health-check 40. Team settings: general 10, members 20, plugins 30. New: project 10 "Project from Git" | | |
| `domains` | menu 20, tab 50, new 20 "Domain" | | |
| `mail` | new 30 "Mailbox" | domains | |
| `databases` | project settings: backups 50. New 40 "Database" | | |
| `analytics` | tab 40, card: visitors 10 | | |
| `uptime` | card: uptime 20. Project settings: alerts 60 | | Checks and alerts stop until you switch it on again. |
| `errors` | card: errors 30 | | |
| `cron` | project settings: cron-jobs 70 | | Scheduled jobs stop running until you switch it on again. |
| `templates` | new 50 "App from a template" | | |
| `usage` | menu 40 | | |
| `storage` (starts off) | card: storage 40, new 60 "File storage" | | |
| `ai` (starts off) | project settings: ai-access 80, new 70 "AI model access" | | Existing keys keep working and costing money. |
| `addons` | team settings: add-ons 40 | | |

Labels and descriptions follow the mockup and the spec.

- [ ] **Step 1: Write the failing tests.**

```ts
// manifests.test.ts
it("lets only core, domains and usage add to the main menu", () => {
  expect(MANIFESTS.filter((m) => m.contributes.menu?.length).map((m) => m.key).sort()).toEqual(["core", "domains", "usage"])
})
it("prefixes every id with its plugin key", () => { /* every item id startsWith(`${key}.`) */ })
it("never repeats an address segment within one place", () => { /* segments per place are unique */ })
it("requires only plugins that exist", () => { /* every requires entry is a known key */ })

// resolve.test.ts
const labels = (off: string[], place: Place, role: Role = "owner") =>
  resolveItems(MANIFESTS, new Set(off), role)[place].map((i) => i.label)
it("builds the menu in order", () =>
  expect(labels([], "menu")).toEqual(["Projects", "Domains", "Activity", "Usage", "Settings"]))
it("builds the tabs in order", () =>
  expect(labels([], "project_tabs")).toEqual(["Overview", "Deployments", "Logs", "Analytics", "Domains", "Variables", "Settings"]))
it("removes everything a switched-off plugin adds", () => {
  expect(labels(["domains"], "menu")).not.toContain("Domains")
  expect(labels(["domains"], "project_tabs")).not.toContain("Domains")
})
it("treats a plugin as off when one it needs is off", () =>
  expect(labels(["domains"], "new_items")).not.toContain("Mailbox"))
it("never switches core off", () => expect(labels(["core"], "menu")).toContain("Projects"))
it("hides an item from a role it isn't for", () => { /* a made-up manifest with roles: ["owner"] is absent for "member" */ })
it("names what depends on a plugin", () =>
  expect(dependentsOf("domains", MANIFESTS, new Set()).map((m) => m.key)).toEqual(["mail"]))
```

- [ ] **Step 2: Run them.** They fail: modules not found.
- [ ] **Step 3: Implement** the types, manifests and both functions.
- [ ] **Step 4: Run them.** They pass.
- [ ] **Step 5: Commit** `feat(console): plugin contract and sample manifests`.

### Task 3: Sample backend and the API clients

**Files:**
- Create: `src/contract/projects.ts`, `src/sample/{store.ts,backend.ts}`, `src/lib/{api-server.ts,api-client.ts,errors.ts}`, `src/app/api/proxy/[...path]/route.ts`
- Test: `src/sample/backend.test.ts`, `src/lib/api-server.test.ts`

**Interfaces:**
- Consumes: Task 2.
- Produces:

```ts
// contract/projects.ts
export type StepName = "code" | "build" | "health" | "live"
export type Step = { name: StepName; state: "done" | "running" | "failed" | "waiting"; seconds: number | null }
export type Deployment = {
  id: string; app: string; kind: "deployment" | "rollback" | "made_live"
  status: "queued" | "building" | "ready" | "error" | "cancelled"
  message: string | null; author: string | null; branch: string; commit: string
  createdAt: string; liveAt: string | null; seconds: number | null
  steps: Step[]; log: string; failure: { title: string; advice: string } | null; canRollBack: boolean
}
export type Environment = { slug: string; name: string; kind: "production" | "staging" | "preview" }
export type Service = { id: string; kind: "app" | "database"; name: string; detail: string; state: "running" | "stopped"; origin: "git" | "imported" | "template" | null }
export type ProjectSummary = { slug: string; name: string; address: string | null; state: "live" | "stopped" | "empty"; deployments: Deployment[] }
export type ProjectDetail = {
  slug: string; name: string; environments: Environment[]; environment: Environment
  address: string | null; services: Service[]; mainApp: string | null; live: Deployment | null
}

// lib/errors.ts
export class ApiError extends Error { status: number }
export class NotConnectedError extends Error {}
// lib/api-server.ts and lib/api-client.ts (the client one calls /api/proxy/*)
export function api<T>(path: string, init?: { method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE"; body?: unknown }): Promise<T>
// sample
export function createStore(now: Date): Store
export function handle(store: Store, method: string, path: string, body: unknown, now: Date): { status: number; body: unknown }
```

**Paths.** These are the shapes stages 2 and 3 will implement for real. Errors are `{ detail: string }`.

| Method and path | Answer |
|---|---|
| `GET /meta/capabilities` | `Capabilities` |
| `GET /plugins`, `PUT /plugins/{key}` with `{ enabled }` | `PluginState[]`. The `PUT` answers 409 for core, or when others depend on it, unless `{ with: string[] }` names them |
| `GET /console/projects` | `ProjectSummary[]`, production, last 30 days |
| `GET /console/projects/{p}?env=` | `ProjectDetail` |
| `GET /console/projects/{p}/deployments?env=&app=`, `GET …/deployments/{id}` | `Deployment[]` newest first, `Deployment` |
| `POST /console/projects/{p}/deploy` with `{ env, app }` | 201 `Deployment`, or 409 "A deployment is already running." |
| `POST /console/projects/{p}/deployments/{id}/rollback`, `…/cancel` | 201 `Deployment`, 200 `Deployment` |
| `POST /console/projects/{p}/make-live` with `{ env }` | 201 `Deployment` in production |
| `GET`, `PATCH /console/projects/{p}/settings/{section}` | `Record<string, string>`, 422 with a plain reason |
| `DELETE /console/projects/{p}` | 204, or 409 with `{ detail, left: string[] }` |
| `GET /console/projects/{p}/cards/{segment}` | that card's data |

**Sample projects.** Times are stored as days before `now`, so the demo always looks current.

| Project | Shows |
|---|---|
| `harbor-cafe`, harbor-cafe.example | Git app `web`, Postgres, six versions, one old failure, one version outside the rollback window, preview `new-menu` |
| `atlas-docs`, atlas-docs.example | Two Git apps `web` (main) and `api`. `api` always fails its health check |
| `field-notes`, field-notes.example | Newest deployment failed: missing module `csv-parse`. Trying again works |
| `old-journal`, old-journal.example | Imported app: one block, no Deploy |
| `spring-campaign` | Empty |

A sample deployment is a function of the clock, not a timer: code 2 s, build 6 s, health 2 s, then live, 10 s in all. Reading it after that gives the final state. `api` fails at 10 s with the title "The new version didn't answer its health check." and the old version stays live.

- [ ] **Step 1: Write the failing tests.** Use a fixed `now` and a helper `at(seconds)`.

```ts
it("runs a deployment to live and replaces the old version", () => {
  const d = call("POST", "/console/projects/harbor-cafe/deploy", { env: "production", app: "web" }, at(0)).body as Deployment
  expect(get(d.id, at(3)).steps.map((s) => s.state)).toEqual(["done", "running", "waiting", "waiting"])
  expect(get(d.id, at(11)).status).toBe("ready")
  expect(detail("harbor-cafe", at(11)).live?.id).toBe(d.id)
})
it("keeps the old version live when the health check fails", () => {
  const before = detailLive("atlas-docs", "api")
  const d = deploy("atlas-docs", "api", at(0))
  expect(get(d.id, at(11))).toMatchObject({ status: "error", liveAt: null })
  expect(detailLive("atlas-docs", "api")).toBe(before)
})
it("starts only one deployment at a time for an app", () => {
  expect(deployRaw("harbor-cafe", "web", at(0)).status).toBe(201)
  expect(deployRaw("harbor-cafe", "web", at(1))).toMatchObject({ status: 409, body: { detail: "A deployment is already running." } })
})
it("refuses to deploy an imported app", () => expect(deployRaw("old-journal", "web", at(0)).status).toBe(409))
it("refuses a rollback outside the window", () => { /* canRollBack false answers 409 */ })
it("cancels while building and not after the build", () => { /* at(3) 200 and "cancelled"; at(9) 409 */ })
it("makes a preview live as a production deployment", () => { /* kind "made_live", env production */ })
it("won't delete a project that has services", () => { /* 409, left: ["web", "database"]; spring-campaign answers 204 */ })
it("needs the dependents named before switching a plugin off", () => { /* domains: 409; with: ["mail"]: both off */ })
it("leaves databases out of services when the plugin is off", () => { /* harbor-cafe services has no database */ })
it("answers 404 with a reason for an unknown project", () => { /* status 404, detail "Project not found." */ })
it.each([["general", { name: " " }], ["health-check", { path: "health" }], ["health-check", { path: "/health", seconds: "0" }]])
  ("refuses a bad value in %s", (section, body) => { /* PATCH answers 422 with a detail */ })
// api-server.test.ts
it("throws NotConnectedError when sample data is off", () => { /* await expect(api("/plugins")).rejects.toThrow(NotConnectedError) */ })
it("turns an error answer into ApiError with the reason", () => { /* status 404, message "Project not found." */ })
```

- [ ] **Step 2: Run them.** They fail.
- [ ] **Step 3: Implement.** The store lives on `globalThis` so it survives reloads of changed code. Health-check seconds are whole numbers from 1 to 600 and the path starts with `/`. The proxy route calls the server `api` and passes status and body through, with no body on 204.
- [ ] **Step 4: Run them.** They pass.
- [ ] **Step 5: Commit** `feat(console): sample backend behind the API client`.

### Task 4: Screen registry and the import rule

**Files:**
- Create: `src/plugins/registry.ts`, `src/plugins/{key}/index.ts` for all 13 keys, `src/lib/capabilities.ts`, `src/components/shell/later.tsx`
- Modify: `eslint.config.mjs`
- Test: `src/plugins/registry.test.ts`

**Interfaces:**
- Consumes: Tasks 2 and 3.
- Produces:

```ts
export type ProjectScreenProps = { project: ProjectDetail; app: string | null; searchParams: Record<string, string | undefined> }
export type Screens = {
  menu?: Record<string, ComponentType>; team_settings?: Record<string, ComponentType>; admin_sections?: Record<string, ComponentType>
  project_tabs?: Record<string, ComponentType<ProjectScreenProps>>
  overview_cards?: Record<string, ComponentType<ProjectScreenProps>>
  project_settings?: Record<string, ComponentType<ProjectScreenProps>>
  new_items?: Record<string, ComponentType>
}
export function screenFor<P extends Place>(place: P, id: string): NonNullable<Screens[P]>[string] | undefined
// lib/capabilities.ts, server only, once per request
export const getCapabilities: () => Promise<Capabilities>
export function findItem(capabilities: Capabilities, place: Place, segment: string): Item | undefined
// components/shell/later.tsx
export function Later(props: { title: string; text: string }): JSX.Element
```

`Later` shows the title, the text and "This screen isn't built yet."

- [ ] **Step 1: Write the failing tests.** For every place and item in `MANIFESTS`, `screenFor(place, item.id)` is defined. An unknown id returns `undefined` and logs one `console.error` that names the id.
- [ ] **Step 2: Run them.** They fail.
- [ ] **Step 3: Implement.** Every item gets `Later` for now, with a sentence saying what the screen will do. Later tasks replace them.
- [ ] **Step 4: Add the lint rule** with `no-restricted-imports`: outside `src/plugins` only `@/plugins/registry` may be imported. Inside a plugin folder nothing from `@/plugins/*` or `../*`.
- [ ] **Step 5: Prove the rule.** Add `import "@/plugins/mail"` to `src/app/page.tsx`, see `pnpm --dir apps/console lint` fail, and remove it.
- [ ] **Step 6: Run everything.** `pnpm console:check` passes.
- [ ] **Step 7: Commit** `feat(console): screens come from a plugin registry`.

### Task 5: Shell

**Files:**
- Create: `src/app/(console)/{layout.tsx,error.tsx,not-found.tsx}`, `src/app/(console)/[menu]/page.tsx`, `src/app/(console)/settings/[section]/page.tsx`, `src/app/(console)/new/[item]/page.tsx`, `src/app/(console)/admin/page.tsx`, `src/components/shell/{main-menu,account-menu,new-menu,page-header,not-available}.tsx`, the `src/components/ui/*` files listed above
- Modify: `src/app/page.tsx` (redirects to `/projects`)
- Test: `src/components/shell/shell.test.tsx`

**Interfaces:**
- Consumes: `getCapabilities`, `findItem`, `screenFor`.
- Produces: `<MainMenu items pathname />`, `<NewMenu items project? env? />`, `<PageHeader title>{actions}</PageHeader>`, `<NotAvailable what back />`.

- [ ] **Step 1: Write the failing tests.**
  - The menu renders the five labels in order as links, and `/projects/harbor-cafe/logs` marks Projects with `aria-current="page"`.
  - "Platform admin" shows for `platform_admin` and not for `owner`.
  - `NewMenu` lists the given items with descriptions, opens by keyboard, and links to `/new/{segment}`, with `project` and `env` added when given.
  - `NotAvailable` shows its text and a link back.
- [ ] **Step 2: Run them.** They fail.
- [ ] **Step 3: Implement**, following the mockup: left menu 212 px wide, and below 820 px a bar on top whose items scroll sideways. The account menu holds the team name, light or dark, and entries for Profile and Sign out that say they come later. `/settings` goes to `/settings/plugins`.
- [ ] **Step 4: Missing screens.** A menu, tab or section not in capabilities shows "This page isn't available. Its plugin may be switched off." with a link to Plugins for owners and admins, and to Projects for others. `NotConnectedError` shows "This console isn't connected to a server yet. Start it with TETRA_SAMPLE_DATA=1 to look around." Test both.
- [ ] **Step 5: Run everything, then look at it.** `pnpm console:check`, then `TETRA_SAMPLE_DATA=1 pnpm console:dev` and open `http://localhost:3100` in both themes.
- [ ] **Step 6: Commit** `feat(console): shell built from capabilities`.

### Task 6: Plugin manager

**Files:**
- Create: `src/plugins/core/plugins-screen.tsx`, `src/plugins/core/panel-map.tsx`
- Modify: `src/plugins/core/index.ts`
- Test: `src/plugins/core/plugins-screen.test.tsx`

**Interfaces:**
- Consumes: `GET /plugins`, `PUT /plugins/{key}`, `GET /meta/capabilities`.
- Produces: the `core.plugins` team settings screen.

- [ ] **Step 1: Write the failing tests** with the client `api` mocked.
  - Core isn't listed. Each other plugin has a switch named by its label, in the right position.
  - Switching off Analytics sends `{ enabled: false }`, refreshes the page and shows "Analytics is off. Its data is kept." with **Undo**, which sends `{ enabled: true }`.
  - Switching off Uptime first asks, showing its `pauses` sentence. Cancel sends nothing.
  - Switching off Domains asks "Mail needs Domains. Switch off both?" and sends `{ enabled: false, with: ["mail"] }`.
  - Switching on Mail while Domains is off asks "Mail needs Domains. Switch on both?" and switches on Domains first.
  - When the request fails with "Server unavailable", the switch returns to its old position and that reason is shown.
  - For a `member` the switches are disabled, with "Only owners and admins can change plugins."
- [ ] **Step 2: Run them.** They fail.
- [ ] **Step 3: Implement**, with the "Your panel right now" map from the mockup, which highlights what the plugin under the pointer or keyboard focus adds.
- [ ] **Step 4: Run them.** They pass. In the browser, switching Domains off removes it from the menu without a reload.
- [ ] **Step 5: Commit** `feat(console): plugin manager`.

### Task 7: Version band and Projects

**Files:**
- Create: `src/lib/{band.ts,format.ts}`, `src/components/project/version-band.tsx`, `src/plugins/core/projects-screen.tsx`
- Test: `src/lib/band.test.ts`, `src/plugins/core/projects-screen.test.tsx`

**Interfaces:**
- Consumes: `ProjectSummary`, `Deployment`.
- Produces:

```ts
export type BandBlock = { ids: string[]; startPct: number; widthPct: number; live: boolean }
export type Band = { blocks: BandBlock[]; failures: { id: string; atPct: number }[] }
export function buildBand(deployments: Deployment[], now: Date, days?: number): Band   // days defaults to 30
export function formatDay(iso: string): string          // "14 Dec", in UTC so server and browser agree
export function formatSeconds(seconds: number): string  // "48 seconds", "2 min 5 s"
<VersionBand deployments now size="small" | "large" selected? onSelect? />
```

**Band rules.** A block runs from the moment a version went live until the next one did, or until now. It is cut at the start of the window. Time before the first version stays empty. Neighbouring past versions that are each narrower than 1% join into one block carrying all their ids. If the joined block is still narrower than 1%, it joins the neighbour before it. The live version is always its own block, drawn at least 6 px wide. Failures are marks at their time and never split a block. Cancelled deployments aren't shown.

- [ ] **Step 1: Write the failing tests.**

```ts
it("gives each version the time it was live", () => {
  const b = buildBand([ready("a", 20), ready("b", 5)], now)   // days ago
  expect(b.blocks).toEqual([
    { ids: ["a"], startPct: near(33.3), widthPct: near(50), live: false },
    { ids: ["b"], startPct: near(83.3), widthPct: near(16.7), live: true },
  ])
})
it("cuts a version that went live before the window", () => { /* ready("a", 90): startPct 0, widthPct 100 */ })
it("marks a failure without splitting the version", () => { /* 1 block, failures [{ id: "x", atPct: near(66.7) }] */ })
it("joins 40 versions made in one hour into one block", () => { /* at most 2 past blocks, every id appears exactly once */ })
it("is empty without deployments", () => expect(buildBand([], now)).toEqual({ blocks: [], failures: [] }))
```

  Projects screen: one row per project with name, address and last change; `field-notes` says "Failed" with the day and "old version still live"; an empty project says "Nothing deployed yet"; searching filters by name and address; no match says "No project matches that name."; no projects at all says "Add your first project" with a link to `/new/project`.
- [ ] **Step 2: Run them.** They fail.
- [ ] **Step 3: Implement.** The small band is hidden from screen readers because the row's text says the same. In the large one each block is a button named, for example, "Rewrite menu page, live from 29 Nov to 8 Dec", or "3 versions, 4 Dec".
- [ ] **Step 4: Run them.** They pass.
- [ ] **Step 5: Commit** `feat(console): projects with a band of versions`.

### Task 8: Project frame

**Files:**
- Create: `src/app/(console)/projects/[project]/{page.tsx,layout.tsx}`, `src/app/(console)/projects/[project]/[tab]/page.tsx`, `src/app/(console)/projects/[project]/settings/[section]/page.tsx`, `src/components/project/{project-header,project-tabs,environment-switch,app-picker}.tsx`, `src/lib/project-link.ts`
- Test: `src/lib/project-link.test.ts`, `src/components/project/project-frame.test.tsx`

**Interfaces:**
- Produces: `projectLink(project: string, tab: string, options?: { env?: string; app?: string; mainApp?: string | null }): string`, and `POST …/deploy` wired to the Deploy button.

- [ ] **Step 1: Write the failing tests.**

```ts
expect(projectLink("harbor-cafe", "logs")).toBe("/projects/harbor-cafe/logs")
expect(projectLink("harbor-cafe", "logs", { env: "production" })).toBe("/projects/harbor-cafe/logs")
expect(projectLink("atlas-docs", "logs", { env: "staging", app: "api", mainApp: "web" })).toBe("/projects/atlas-docs/logs?env=staging&app=api")
expect(projectLink("atlas-docs", "logs", { app: "web", mainApp: "web" })).toBe("/projects/atlas-docs/logs")
```

  - Tabs keep `env` and `app` when you move between them.
  - The environment switch lists Production, other environments, then previews, and keeps the tab.
  - The app picker shows on Deployments, Logs, Variables and Settings only when there are two or more apps.
  - Visit site and Deploy are hidden for `spring-campaign`. Deploy is hidden for `old-journal`.
  - Deploy is disabled while its request is open. A 409 shows its reason.
  - An unknown project shows "Project not found." with a link to Projects. `?env=gone` shows "This environment no longer exists." with a link to Production. An unknown `?app=` uses the main app.
- [ ] **Step 2: Run them.** They fail.
- [ ] **Step 3: Implement.** `/projects/{p}` goes to `/overview`, `/projects/{p}/settings` to `/settings/general`. Visit site opens the address in a new tab. After Deploy, go to the new deployment on the Deployments tab.
- [ ] **Step 4: Run them.** They pass.
- [ ] **Step 5: Commit** `feat(console): project header, tabs and environment switch`.

### Task 9: Overview

**Files:**
- Create: `src/plugins/core/overview-screen.tsx`, `src/plugins/analytics/visitors-card.tsx`, `src/plugins/uptime/uptime-card.tsx`, `src/plugins/errors/errors-card.tsx`, `src/plugins/storage/storage-card.tsx`
- Modify: the matching `index.ts` files
- Test: `src/plugins/core/overview-screen.test.tsx`

**Interfaces:**
- Consumes: `VersionBand`, `screenFor("overview_cards", id)`, `POST …/rollback`, `POST …/make-live`, `GET …/cards/{segment}`.

- [ ] **Step 1: Write the failing tests.**
  - Shows address, version message, branch and short commit, who and when, and "in 48 seconds". When the message or author is missing it shows the short commit and leaves the author out.
  - Choosing a past block with `canRollBack` offers "Roll back to this version". Without it: "Its image is no longer kept." with "Build this commit again", which deploys. A joined block offers "See these versions", which opens Deployments.
  - Cards appear in order for plugins that are on. If one card's request fails, it says "Visitors couldn't be loaded." and the others still show.
  - On a preview: "Visitors don't see this version." and **Make it live**, and no band.
  - `old-journal`: "Imported from another server. Deploying from Git isn't available for this app."
  - `spring-campaign`: "Add an app to put this project online." with "+ New" for this project.
- [ ] **Step 2: Run them.** They fail.
- [ ] **Step 3: Implement.** Leave out the mockup's picture of the site: nothing in the backend makes one, and the spec forbids invented values. Its place goes to the live details. Uptime says since when it has been counting.
- [ ] **Step 4: Run them.** They pass.
- [ ] **Step 5: Commit** `feat(console): project overview with plugin cards`.

### Task 10: Deployments

**Files:**
- Create: `src/plugins/core/deployments-screen.tsx`, `src/plugins/core/deployment-detail.tsx`
- Test: `src/plugins/core/deployments-screen.test.tsx`

**Interfaces:**
- Consumes: the deployment paths from Task 3, `?id=` for the chosen deployment.

- [ ] **Step 1: Write the failing tests** with fake timers.
  - The list is newest first, with a word for each state, not colour alone. Rollbacks and made-live ones say so.
  - The steps read "Get code", "Build", "Health check", "Go live" with their state or time.
  - While it runs, the detail is read again every second and stops after the final state.
  - The log follows new lines unless the person has scrolled up.
  - A failure shows its title and advice above the log, and "Visitors still see the old version."
  - Cancel shows until the build is done, Try again on failed or cancelled ones, Roll back on past ones with `canRollBack`. Each is disabled while its request is open, and two quick clicks send one request.
  - When a read fails while running, it says "Connection lost. Trying again." and keeps trying.
  - No deployments: "Nothing deployed yet" with Deploy. Imported app: the sentence from Task 9.
- [ ] **Step 2: Run them.** They fail.
- [ ] **Step 3: Implement.** Below 820 px the list comes first and choosing an entry scrolls to the detail. The log is plain text and never treated as HTML.
- [ ] **Step 4: Run them.** They pass. In the browser, deploy `harbor-cafe` (goes live) and the `api` app of `atlas-docs` (fails its health check, old version stays).
- [ ] **Step 5: Commit** `feat(console): deployments with live steps and log`.

### Task 11: Project settings

**Files:**
- Create: `src/components/project/settings-form.tsx`, `src/plugins/core/{general,git,build,health-check}-section.tsx`, `src/plugins/databases/backups-section.tsx`, `src/plugins/uptime/alerts-section.tsx`, `src/plugins/cron/cron-section.tsx`
- Test: `src/plugins/core/project-settings.test.tsx`

**Interfaces:**
- Consumes: `GET`, `PATCH …/settings/{section}`, `DELETE /console/projects/{p}`.
- Produces: `<SettingsForm project section fields />` with `type Field = { name: string; label: string; help?: string; type?: "text" | "time" | "number" | "email" }`.

Fields: General `name`. Git `repository`, `branch`. Build `folder`, `build`, `start`. Health check `path`, `seconds`. Backups `time`, `days`. Alerts `email`. Labels and help follow the mockup. Cron jobs is a list with each job's last result.

- [ ] **Step 1: Write the failing tests.**
  - The side list follows capabilities. Switching Databases off removes Backups.
  - Saving sends only changed fields and shows "Changes saved". With no change the button is disabled.
  - A 422 shows its reason next to the form and keeps what was typed.
  - Git, Build and Health check are absent for `old-journal`.
  - Delete for `harbor-cafe` is refused before asking for a name and lists what is left, each with a link. For `spring-campaign` it needs the exact name typed, then goes to Projects.
- [ ] **Step 2: Run them.** They fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** They pass.
- [ ] **Step 5: Commit** `feat(console): project settings built from plugins`.

### Task 12: Whole-app checks and the owner's walk-through

**Files:**
- Create: `apps/console/playwright.config.ts`, `apps/console/e2e/{flows,quality}.spec.ts`, `apps/console/README.md`
- Modify: `.github/workflows/ci.yml`, `CLAUDE.md` (one paragraph on `apps/console`)

- [ ] **Step 1: Configure Playwright** with `channel: "chrome"`, so no browser is downloaded, and a web server on port 3100 with sample data on. Tests run one at a time, because they share the store. A development-only `POST /api/sample/reset` restores it before each test and answers 404 when sample data is off.
- [ ] **Step 2: Write `flows.spec.ts`:** deploy `harbor-cafe` and see it live; deploy `api` in `atlas-docs` and see the old version stay; roll back from the band; open the failed build in `field-notes` and try again; switch Domains and Mail off and on, checking the menu, tabs and "+ New"; open `/domains` while it is off; make the `new-menu` preview live.
- [ ] **Step 3: Write `quality.spec.ts`:** for Projects, Overview, Deployments, Project settings and Plugins, in light and dark, axe finds no serious or critical problem, and at 375 px `scrollWidth` equals `innerWidth`. Repeat the width check after renaming a project to 120 characters without spaces. Reach and press Deploy with the keyboard only.
- [ ] **Step 4: Run them.** `pnpm --dir apps/console exec playwright test` passes. Fix what they find.
- [ ] **Step 5: Add them to CI** in the `console` job. `ubuntu-latest` has Chrome.
- [ ] **Step 6: Write the README:** how to start with sample data, how a plugin adds something, and the rule on imports.
- [ ] **Step 7: Final run.** `pnpm console:check`, `pnpm console:build`, `pnpm web:check` and the Playwright tests all pass.
- [ ] **Step 8: Commit** `test(console): whole-app flows and accessibility`.
- [ ] **Step 9: Show the owner.** Start it with sample data and open it. Stage 2 gets its own plan once the owner has clicked through this.
