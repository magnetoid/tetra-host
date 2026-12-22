# Console stage 4f: Platform admin Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Platform admins do their work in the new console: an overview with provider status, teams, admins, plans, AI credits and the audit log, beside the Plugins section that is already there.

**Architecture:** The backend already answers all of it (`/admin/overview`, `/status`, `/admin`, `/tenants*`, `/plans*`, `/billing/credits*`, `/audit*`), so this stage adds no `/api/v1` route. The console's `/admin/{section}` page and side menu exist and show whatever the manifests list under `admin_sections`. Each section is one manifest line plus one screen: the core's for Overview, Teams, Admins and Audit log, the `usage` plugin's for Plans and AI credits, because their endpoints are guarded by `require_plugin("usage", level="platform")`. The one backend change is that an audit event says which team it belongs to. The sample backend answers the same endpoints.

**Tech Stack:** FastAPI, SQLAlchemy and pytest in `app/`. Next.js 16, React 19, vitest and Playwright in `apps/console`. argparse and httpx in `tetra_cli`.

**Spec:** `docs/superpowers/specs/2026-12-15-project-first-console-design.md` ("Main menu", the row "Super admin, teams, plans, credits, admins, audit" and the row "Overview (dashboard)" of "Where today's pages go", "Look and behaviour").

## Global Constraints

- Nothing is put on a server. No push, no deploy script.
- Tests call no provider. Run one pytest at a time, with `.venv/bin/python -m pytest`.
- Interface text is in plain words, sentence case, with no em dashes and no all-capital labels. People see "team", never "tenant".
- Only a platform admin sees any of this. Everybody else gets "Platform admins only" and no request for platform data is made for them.
- Suspend, Reject, Archive and Add credit ask before they act. Approve and Reactivate don't.
- Every list has an empty state that says what to do next. If one source fails, the rest of the page still shows and the failed part says so.
- Works from 375 px wide, by keyboard, with visible focus. No card around everything, no gradient.
- No file outside `apps/console/src/plugins/` imports a plugin, and a plugin imports no other plugin. Shared types go in `src/contract/`, shared helpers in `src/lib/`.
- `apps/console` imports nothing from `apps/web`.
- The sample backend answers every endpoint a screen uses, with the same payload as the real one.
- A manifest item and its screen land in the same commit: `src/plugins/registry.test.ts` fails on an item without a screen. After changing a manifest run `UPDATE_SNAPSHOTS=1 .venv/bin/python -m pytest tests/test_plugin_manifests.py`.
- Regenerate `tests/test_openapi_snapshot.py`'s snapshot only in Task 1, the only task that changes the contract.
- Commit after each task. Don't push.

## Decisions this plan makes

Worth a look while reading, because the spec only names the sections:

- **Side menu:** Overview 10, Teams 20, Admins 30, Plans 40, AI credits 50, Audit log 60, Plugins 90 (already there). Addresses: `/admin/overview`, `/admin/teams`, `/admin/admins`, `/admin/plans`, `/admin/ai-credits`, `/admin/audit-log`.
- **Admins is a list to read.** It shows the people from `GET /admin` whose role is `platform_admin`. The backend has no endpoint that makes or removes a platform admin, so the screen says they are set up on the server.
- **Provider status is on Overview,** as two lists: what works right now (`GET /status`) and which providers are connected (`GET /admin`).
- **No "New team" and no plan change for a team.** The old dashboard and the CLI have neither. Teams come from sign-up and are approved here.
- **Pricing rules stay in the CLI** (`tetra billing pricing`). The old dashboard had no page for them.
- **The audit log shows action codes** (`tenant.approve`), because its filter matches them.
- **The "Classic dashboard" link** leads to `/dashboard` for everybody, now that platform admins have their screens here.

## Review Focus

- A team owner opens `/admin/teams` by typing the address: they read "Platform admins only" and the console asks the backend for no teams. (Task 3)
- Two admins act on the same waiting team: the second one's 409 is answered with the console's own sentence and a fresh list, not the backend's sentence about a "tenant". (Task 3)
- `GET /status` or `GET /admin` fails: Overview still shows teams, totals and latest changes, and the failed part says it couldn't be loaded. (Task 4)
- Usage is switched off for everyone: Plans and AI credits leave the side menu, their addresses say the plugin is off, and the other sections work. (Task 5)
- Somebody types `0`, `-5`, `abc` or `12.345` as the credit to add: nothing is sent and a sentence says what to type. (Task 6)

## Test setup for the console's screens

Every screen test in Tasks 3 to 7 sets up as `apps/console/src/plugins/storage/storage.test.tsx` does, and the snippets below use its names:

- `server` and `client` are the mocks of `api` in `@/lib/api-server` and `@/lib/api-client`. Both answer from one sample store made in `beforeEach`.
- `role` is what the `/meta/capabilities` answer gives as `person.role`. It is `"platform_admin"` unless a test changes it.
- `refused` is a part of a path. While it is set, `server` rejects a matching path with `new ApiError(502, { detail: "Down" })`.
- `admin(section)` renders `AdminSectionPage({ params: Promise.resolve({ section }) })` from `@/app/(console)/admin/[section]/page` with the `Toaster`, through `renderServer`.
- `asked()` is `server.mock.calls.map(([path]) => path)`.

---

### Task 1: An audit event says which team it belongs to

**Files:**
- Modify: `app/api/contracts.py` (`AuditEventSummary`), `app/api/routes.py` (`_audit_event_summary`, `api_admin_overview`, `api_audit_log`, `api_audit_log_csv`), `tetra_cli/cli.py` (`cmd_audit`)
- Test: `tests/test_audit_team.py`, `tests/test_cli.py`
- Snapshot: `tests/test_openapi_snapshot.py`'s file

**Interfaces:**
- Produces: `AuditEventSummary.team: str = ""`, the name of the event's team, empty when the event has no team or the team is gone. Present in `GET /audit`, in `recent_events` of `GET /admin/overview`, and as a last CSV column `team` in `GET /audit/export.csv`.

- [ ] **Step 1: Write the failing tests** in `tests/test_audit_team.py`, with the file's `people` fixture:

```python
def test_the_audit_log_names_the_team(client, people):
    # one event made by a member of a team, one made with no team (tenant_id None)
    events = client.get("/api/v1/audit", headers=platform).json()["events"]
    assert {e["action"]: e["team"] for e in events}[TEAM_ACTION] == TEAM_NAME
    assert {e["action"]: e["team"] for e in events}[NO_TEAM_ACTION] == ""

def test_the_overview_and_the_csv_name_the_team(client, people):
    assert client.get("/api/v1/admin/overview", headers=platform).json()["recent_events"][0]["team"] == TEAM_NAME
    lines = client.get("/api/v1/audit/export.csv", headers=platform).text.splitlines()
    assert lines[0].endswith(",team") and lines[1].endswith(f",{TEAM_NAME}")
```

Take the team action, the names and the platform admin's headers from what the file's existing tests already set up. In `tests/test_cli.py` add `test_audit_shows_the_team`: with a mocked `/audit` answer holding `"team": "Acme"`, `tetra audit` prints `Acme` and `tetra audit --csv` has `team` as its last header.

- [ ] **Step 2: Run them.** `.venv/bin/python -m pytest tests/test_audit_team.py -q`, then `.venv/bin/python -m pytest tests/test_cli.py -q -k audit`. Expected: the three new tests FAIL (`KeyError: 'team'` or a missing column).

- [ ] **Step 3: Implement.** Replace `_audit_event_summary(event)` with `async def _audit_event_summaries(session: AsyncSession, events: list[AuditEvent]) -> list[AuditEventSummary]`, which loads the names of the events' tenants in one query. Use it in the three handlers. The CSV gets `team` as its last column so that older readers of the file keep their column numbers. `cmd_audit` prints the team after the actor when there is one, and adds the CSV column.

- [ ] **Step 4: Run them again,** plus `tests/test_audit.py` and `tests/test_admin_overview_api.py`. Expected: PASS.

- [ ] **Step 5: Refresh the contract snapshot.** `UPDATE_SNAPSHOTS=1 .venv/bin/python -m pytest tests/test_openapi_snapshot.py -q`. Expected: the diff of the snapshot file is only the new `team` property of `AuditEventSummary`.

- [ ] **Step 6: Commit.** `git commit -m "feat: an audit event says which team it belongs to"`

### Task 2: The sample backend answers the platform endpoints

**Files:**
- Create: `apps/console/src/contract/platform.ts`, `apps/console/src/sample/platform.ts`
- Modify: `apps/console/src/contract/usage.ts`, `apps/console/src/sample/store.ts` (`Store.platform`, `createStore`), `apps/console/src/sample/backend.ts` (ask `platform(...)` where `team(...)` is asked), `apps/console/src/lib/format.ts`
- Test: `apps/console/src/sample/backend.test.ts`, `apps/console/src/lib/format.test.ts`

**Interfaces:**
- Produces, in `src/contract/platform.ts` (field names are the backend's, snake_case):

```ts
export type TeamState = "pending" | "active" | "suspended" | "rejected"
export type TeamChange = "approve" | "reject" | "suspend" | "reactivate"
export type PlatformTeam = { id: string; name: string; slug: string; is_active: boolean; status: TeamState; plan_key: string }
export type AuditEvent = { actor_email: string; action: string; target: string; details: string; created_at: string; team: string }
export type AuditPage = { events: AuditEvent[]; total: number; limit: number; offset: number }
export type PlatformOverview = {
  tenant_status: { active: number; pending: number; suspended: number; rejected: number; total: number }
  totals: { tenants: number; admins: number; apps: number; databases: number; plans: number }
  committed_resources: { cpu_millicores: number; mem_mb: number; disk_mb: number }
  revenue: { resale_total_usd: number; margin_total_usd: number; resale_30d_usd: number; charges: number }
  ai: { credit_float_usd: number; spend_30d_usd: number; requests_30d: number }
  pending_tenants: PlatformTeam[]
  recent_events: AuditEvent[]
}
export type Health = { overall: string; updated_at: string; components: { name: string; status: "operational" | "degraded" | "down"; detail: string }[] }
export type StaffMember = { id: string; email: string; full_name: string; is_active: boolean; role: string }
export type Staff = { admins: StaffMember[]; providers: { name: string; status: "connected" | "not_configured"; detail: string }[] }
```

- Produces, in `src/contract/usage.ts`:

```ts
export type Plan = {
  id: string; key: string; name: string; description: string; price_cents: number; currency: string
  max_apps: number; max_domains: number; max_mailboxes: number; mail_storage_mb: number
  cpu_millicores: number; mem_mb: number; disk_mb: number; is_archived: boolean; sort_order: number
}
export type PlanInput = Omit<Plan, "id" | "is_archived">
export type TeamCredit = { tenant_id: string; tenant_name: string; balance_usd: number; spend_30d_usd: number; requests_30d: number }
```

- Produces: `formatUsd(amount: number): string` in `src/lib/format.ts`: `formatUsd(1234.5) === "$1,234.50"`, `formatUsd(0) === "$0.00"`.
- Produces: `samplePlatform(now: Date): SamplePlatform` and `platform(p: SamplePlatform, method: string, parts: string[], query: (name: string) => string | null, data: Record<string, unknown>): Answer | null` in `src/sample/platform.ts`. It answers `GET admin/overview`, `GET status`, `GET admin`, `GET tenants`, `POST tenants/{slug}/{approve|reject|suspend|reactivate}`, `GET plans` (with `include_archived`), `POST plans`, `PATCH plans/{id}`, `POST plans/{id}/archive`, `GET billing/credits/overview`, `POST billing/credits`, `GET audit` (with `limit`, `offset`, `action`, `actor`), and `null` for anything else.
- The sample's fixed data, which later tasks assert on:
  - Teams, in this order: Northlight Studio `northlight` active `pro`; Harbor Cafe `harbor-cafe` active `starter`; Field Notes `field-notes` pending `starter`; Paper Kite `paper-kite` pending, no plan; Old Mill `old-mill` suspended `starter`; Tin Drum `tin-drum` rejected, no plan.
  - Plans: `starter` "Starter" 900 cents usd, 3 apps, 5 domains, 5 mailboxes, 5120 MB mail, 1000 millicores, 2048 MB, 10240 MB, order 10. `pro` "Pro" 2900 cents, 10, 25, 25, 25600, 4000, 8192, 51200, order 20. `legacy` "Legacy" 500 cents, archived, order 30.
  - Credit: Northlight Studio 42.5 balance, 17.25 spent, 1280 calls; Harbor Cafe 0, 0, 0; Old Mill 3.1, 0, 0.
  - Staff: Sam Reed `platform_admin`, Ada Lind `admin`. Providers: Mailcow connected, Cloudflare not_configured "Missing API token".
  - Health: Control plane API, Applications and DNS operational; AI gateway degraded "No answer in 10 seconds".
  - Overview: `tenant_status` is counted from the teams above, `pending_tenants` are the waiting ones and `recent_events` the 10 newest audit events. `totals`: 9 admins, 14 apps, 4 databases, and plans counted from the plans that aren't archived. `committed_resources`: 9000 millicores, 18432 MB, 92160 MB. `revenue` is all 0. `ai`: `credit_float_usd` is the sum of the balances above (45.6), `spend_30d_usd` 17.25, `requests_30d` 1280.
  - Audit, newest first, 50 in all: the sample team's 48 events with `team: "Northlight Studio"`, and two with no team, both by `sam@northlight.example`: `tenant.approve` on `harbor-cafe` 5 minutes ago, which makes it the newest of all, and `tenant.suspend` on `old-mill` 3 days ago.

- [ ] **Step 1: Write the failing tests** in `src/sample/backend.test.ts`, with the file's `call(method, path, body)`, which gives `{ status, body }`:

```ts
it("moves a team through its states, and refuses a step that doesn't fit", () => {
  const teams = () => call("GET", "/tenants").body as PlatformTeam[]
  expect(teams().map((t) => t.status)).toEqual(["active", "active", "pending", "pending", "suspended", "rejected"])
  expect(call("POST", "/tenants/field-notes/approve")).toMatchObject({ status: 200, body: { status: "active" } })
  expect(call("POST", "/tenants/field-notes/approve").status).toBe(409)
  expect(call("POST", "/tenants/no-such/approve").status).toBe(404)
  expect((call("GET", "/admin/overview").body as PlatformOverview).tenant_status).toMatchObject({ active: 3, pending: 1 })
  expect((call("GET", "/audit?action=tenant.approve").body as AuditPage).events[0]).toMatchObject({ target: "field-notes", team: "" })
})
it("keeps plans: new, changed, archived", () => {
  const made = call("POST", "/plans", TEAM_PLAN)                      // a PlanInput with key "team"
  expect(made).toMatchObject({ status: 200, body: { key: "team", is_archived: false } })
  expect(call("POST", "/plans", TEAM_PLAN).status).toBe(422)          // the key is taken
  const id = (made.body as Plan).id
  expect(call("PATCH", `/plans/${id}`, { max_apps: 7 }).body).toMatchObject({ max_apps: 7, name: TEAM_PLAN.name })
  call("POST", `/plans/${id}/archive`)
  expect((call("GET", "/plans").body as Plan[]).map((p) => p.key)).toEqual(["starter", "pro"])
  expect((call("GET", "/plans?include_archived=true").body as Plan[]).map((p) => p.key)).toEqual(["starter", "pro", "legacy", "team"])
})
it("adds credit to a team", () => {
  const rows = () => call("GET", "/billing/credits/overview").body as TeamCredit[]
  const harbor = rows().find((r) => r.tenant_name === "Harbor Cafe")!
  expect(call("POST", "/billing/credits", { tenant_id: harbor.tenant_id, amount_usd: 10 })).toMatchObject({ status: 200, body: { balance_usd: 10 } })
  expect(rows().find((r) => r.tenant_id === harbor.tenant_id)!.balance_usd).toBe(10)
  expect(call("POST", "/billing/credits", { tenant_id: harbor.tenant_id, amount_usd: 0 }).status).toBe(422)
})
it("pages and filters the audit log", () => {
  const all = (call("GET", "/audit?limit=200").body as AuditPage).events
  expect(call("GET", "/audit?limit=2&offset=2").body).toMatchObject({ total: 50, limit: 2, offset: 2, events: [all[2], all[3]] })
  const adas = (call("GET", "/audit?actor=ada").body as AuditPage).events
  expect(adas.length).toBeGreaterThan(0)
  expect(adas.every((e) => e.actor_email === "ada@northlight.example")).toBe(true)
})
```

`TEAM_PLAN` has `sort_order: 40`, so it lists after Legacy.

In `src/lib/format.test.ts`: the two `formatUsd` values above.

- [ ] **Step 2: Run them.** `pnpm --dir apps/console exec vitest run src/sample/backend.test.ts src/lib/format.test.ts`. Expected: FAIL, the sample answers 404 or 501 and `formatUsd` isn't exported.

- [ ] **Step 3: Implement** the contract, `formatUsd`, `samplePlatform`, `platform` and the wiring. A change of state is allowed as in the backend: approve and reject only from pending, suspend only from active, reactivate only from suspended or rejected. Each change adds an audit event (`tenant.{change}`, target the slug, no team), so the overview and the log agree. Read the real handlers in `app/api/routes.py` for status codes instead of guessing.

- [ ] **Step 4: Run them again.** Expected: PASS.

- [ ] **Step 5: Commit.** `git commit -m "feat: the console's sample answers the platform endpoints"`

### Task 3: Teams

**Files:**
- Create: `apps/console/src/plugins/core/platform/teams-screen.tsx`, `apps/console/src/plugins/core/platform/team-actions.tsx`, `apps/console/src/plugins/core/platform/words.ts`
- Modify: `app/modules/core/plugin.py` (add `Item("core.teams", "Teams", 20)` to `admin_sections`), `apps/console/src/plugins/core/index.ts`, `apps/console/src/sample/manifests.json` (by the snapshot command)
- Test: `apps/console/src/plugins/core/platform/teams.test.tsx`, `tests/test_plugin_state.py`

**Interfaces:**
- Consumes: `PlatformTeam`, `TeamChange` (Task 2).
- Produces: `TeamsScreen` (server component, no props); `TeamActions({ team }: { team: PlatformTeam })` (client component, also used by Task 4); in `words.ts`, `STATE: Record<TeamState, string>` = `{ pending: "Waiting", active: "Active", suspended: "Suspended", rejected: "Rejected" }`.

Exact copy:
- Heading "Teams". Under it: "Every team on this platform. New teams wait here until you approve them."
- The list is named "Teams" (`aria-label`). Waiting teams come first, then the rest in the backend's order. A row shows the name, the slug, the state and the plan key, or "No plan".
- Buttons: "Approve" and "Reject" on a waiting team, "Suspend" on an active one, "Reactivate" on a suspended or rejected one. Each has `aria-label` "{Button} {team name}".
- Confirm before Suspend: title "Suspend {name}?", text "Its people can't use the panel until you reactivate it.", button "Suspend". Before Reject: title "Reject {name}?", text "You can reactivate it later.", button "Reject".
- Toasts: "{name} approved", "{name} rejected", "{name} suspended", "{name} reactivated".
- On a 409: "{name} was changed by somebody else. The list is up to date now." and the list is refreshed.
- Empty: "No teams yet. A team appears here when somebody signs up."

- [ ] **Step 1: Write the failing tests.** In `tests/test_plugin_state.py`, `test_the_core_lists_teams_for_platform_admins`: `PluginStateService.items(tenant, "platform_admin")["admin_sections"]` holds an item with key `core.teams`, and for role `owner` the list is empty. In `teams.test.tsx`, with the setup described above:

```tsx
it("lists teams with the waiting ones first", async () => {
  await admin("teams")
  const rows = within(screen.getByRole("list", { name: "Teams" })).getAllByRole("listitem")
  expect(rows.map((li) => li.querySelector("p")?.textContent)).toEqual([
    "Field Notes", "Paper Kite", "Northlight Studio", "Harbor Cafe", "Old Mill", "Tin Drum",
  ])
  expect(within(rows[0]).getByText("Waiting")).toBeInTheDocument()
  expect(within(rows[1]).getByText("No plan")).toBeInTheDocument()
})
it("approves at once, and asks before suspending", async () => {
  await admin("teams")
  await userEvent.click(screen.getByRole("button", { name: "Approve Field Notes" }))
  expect(client).toHaveBeenCalledWith("/tenants/field-notes/approve", { method: "POST" })
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  await userEvent.click(screen.getByRole("button", { name: "Suspend Harbor Cafe" }))
  expect(client).not.toHaveBeenCalledWith("/tenants/harbor-cafe/suspend", expect.anything())
  await userEvent.click(within(screen.getByRole("alertdialog", { name: "Suspend Harbor Cafe?" })).getByRole("button", { name: "Suspend" }))
  expect(client).toHaveBeenCalledWith("/tenants/harbor-cafe/suspend", { method: "POST" })
})
it("says so when somebody else was faster", async () => {
  await admin("teams")
  client.mockRejectedValueOnce(new ApiError(409, { detail: "Cannot approve a tenant in status 'active'." }))
  await userEvent.click(screen.getByRole("button", { name: "Approve Field Notes" }))
  expect(await screen.findByText("Field Notes was changed by somebody else. The list is up to date now.")).toBeInTheDocument()
  expect(screen.queryByText(/tenant/)).not.toBeInTheDocument()
  expect(router.refresh).toHaveBeenCalled()
})
it("is for platform admins only", async () => {
  role = "owner"
  await admin("teams")
  expect(screen.getByText(/platform admins/i)).toBeInTheDocument()
  expect(asked()).not.toContain("/tenants")
})
```

- [ ] **Step 2: Run them.** `.venv/bin/python -m pytest tests/test_plugin_state.py -q -k teams` and `pnpm --dir apps/console exec vitest run src/plugins/core/platform/teams.test.tsx`. Expected: FAIL (no such item; the page shows the switched-off notice).

- [ ] **Step 3: Implement.** Add the manifest item, run `UPDATE_SNAPSHOTS=1 .venv/bin/python -m pytest tests/test_plugin_manifests.py`, add `"core.teams": TeamsScreen` under `admin_sections` in `src/plugins/core/index.ts`, write the two components with the copy above. `TeamActions` follows `members-manager.tsx`: `api` and `reasonOf` from `@/lib/api-client`, `toast`, `router.refresh()`, `ConfirmDialog`.

- [ ] **Step 4: Run them again,** plus `pnpm --dir apps/console exec vitest run src/plugins/registry.test.ts` and `.venv/bin/python -m pytest tests/test_plugin_manifests.py -q`. Expected: PASS.

- [ ] **Step 5: Commit.** `git commit -m "feat: platform admins approve and suspend teams in the console"`

### Task 4: Overview and Admins

**Files:**
- Create: `apps/console/src/plugins/core/platform/overview-screen.tsx`, `apps/console/src/plugins/core/platform/admins-screen.tsx`
- Modify: `app/modules/core/plugin.py` (`Item("core.overview", "Overview", 10)`, `Item("core.admins", "Admins", 30)`), `apps/console/src/plugins/core/index.ts`, `apps/console/src/plugins/core/platform/words.ts`, `apps/console/src/components/shell/rail.tsx`, `apps/console/src/sample/manifests.json`
- Test: `apps/console/src/plugins/core/platform/overview.test.tsx`, `apps/console/src/components/shell/classic.test.tsx`

**Interfaces:**
- Consumes: `PlatformOverview`, `Health`, `Staff` (Task 2), `TeamActions`, `STATE` (Task 3), `formatUsd` (Task 2).
- Produces: `OverviewScreen`, `AdminsScreen` (server components, no props); in `words.ts`, `HEALTH = { operational: "Working", degraded: "Slow or failing", down: "Down" }` and `PROVIDER = { connected: "Connected", not_configured: "Not set up" }`.

Overview, top to bottom. Each part is a `section` labelled by its `h2`, holding a list or numbers. Numbers are a `dl` in which each `div` holds one `dt` and its `dd`:
1. "Waiting for approval": `pending_tenants`, each with `TeamActions`. Left out when there are none.
2. "Health": the components of `GET /status` with their word and detail. On failure: "Health couldn't be loaded."
3. "Providers": the providers of `GET /admin`. On failure: "Providers couldn't be loaded."
4. "Teams": Active, Waiting, Suspended, Rejected, with a link "All teams" to `/admin/teams`.
5. "In total": People (`totals.admins`), Apps, Databases, Plans.
6. "Promised to teams": vCPU (`cpu_millicores / 1000`, one decimal at most), Memory and Disk in GB (`mb / 1024`, one decimal at most).
7. "Sales": All time, Margin, Last 30 days, with `formatUsd`. Left out when all three are 0.
8. "AI": Credit held for teams, Spent in 30 days, Calls in 30 days. Left out when all three are 0.
9. "Latest changes": the 5 newest `recent_events` as "{actor_email} · {action} · {target}", with a link "Audit log" to `/admin/audit-log`. Empty: "Nothing has been recorded yet."

The three requests go out together with `Promise.allSettled`. If `/admin/overview` itself fails the error goes up to the page's error screen, since nothing would be left to show.

Admins: heading "Admins", text "People who can open Platform admin. They are set up on the server, not here.", a list named "Platform admins" of the `admins` whose `role` is `platform_admin`, each with name and email, and "(you)" after the signed-in person.

- [ ] **Step 1: Write the failing tests** in `overview.test.tsx`:

```tsx
it("opens on Overview", async () => {
  // `redirect` of `@/test/navigation` throws a `Redirected` that holds the address.
  await expect(AdminPage()).rejects.toMatchObject({ to: "/admin/overview" })
})
it("shows who is waiting, what works and what is connected", async () => {
  await admin("overview")
  const waiting = within(screen.getByRole("region", { name: "Waiting for approval" }))
  expect(waiting.getByRole("button", { name: "Approve Paper Kite" })).toBeInTheDocument()
  const health = within(screen.getByRole("region", { name: "Health" }))
  expect(health.getByText("AI gateway").closest("li")).toHaveTextContent("Slow or failing")
  expect(within(screen.getByRole("region", { name: "Providers" })).getByText("Cloudflare").closest("li")).toHaveTextContent("Not set up")
  expect(within(screen.getByRole("region", { name: "Teams" })).getByText("Waiting").closest("div")).toHaveTextContent("2")
})
it("still shows the rest when health can't be loaded", async () => {
  refused = "/status"
  vi.spyOn(console, "error").mockImplementation(() => {})
  await admin("overview")
  expect(screen.getByText("Health couldn't be loaded.")).toBeInTheDocument()
  expect(screen.getByRole("region", { name: "Providers" })).toBeInTheDocument()
  expect(screen.getByRole("region", { name: "Latest changes" })).toBeInTheDocument()
})
it("leaves out money parts that are all zero", async () => {
  await admin("overview")
  expect(screen.getByRole("region", { name: "AI" })).toHaveTextContent("$45.60")   // 42.5 + 0 + 3.1 of credit held
  expect(screen.queryByRole("region", { name: "Sales" })).not.toBeInTheDocument()   // the sample has sold nothing
})
it("lists platform admins only", async () => {
  await admin("admins")
  const people = within(screen.getByRole("list", { name: "Platform admins" })).getAllByRole("listitem")
  expect(people.map((li) => li.querySelector("p")?.textContent)).toEqual(["Sam Reed (you)"])
})
```

In `classic.test.tsx`, change the platform admin's expectation from `/classic/super-admin` to `/classic/dashboard`.

- [ ] **Step 2: Run them.** `pnpm --dir apps/console exec vitest run src/plugins/core/platform/overview.test.tsx src/components/shell/classic.test.tsx`. Expected: FAIL.

- [ ] **Step 3: Implement** the two manifest items, the snapshot, the two screens and their registration. In `rail.tsx` the classic link becomes `classicHref("/dashboard")` for every role.

- [ ] **Step 4: Run them again,** plus `src/plugins/registry.test.ts` and `tests/test_plugin_manifests.py`. Expected: PASS.

- [ ] **Step 5: Commit.** `git commit -m "feat: platform overview and admins in the console"`

### Task 5: Plans

**Files:**
- Create: `apps/console/src/plugins/usage/plans-screen.tsx`, `apps/console/src/plugins/usage/plans-manager.tsx`, `apps/console/src/plugins/usage/plan-form.tsx`, `apps/console/src/plugins/usage/numbers.ts`
- Modify: `app/modules/billing/plugin.py` (add `admin_sections=(Item("usage.plans", "Plans", 40),)` to `Contributes`), `apps/console/src/plugins/usage/index.ts`, `apps/console/src/sample/manifests.json`
- Test: `apps/console/src/plugins/usage/plans.test.tsx`, `apps/console/src/plugins/usage/numbers.test.ts`, `tests/test_plugin_state.py`

**Interfaces:**
- Consumes: `Plan`, `PlanInput` (Task 2).
- Produces, in `numbers.ts`: `toInput(form: PlanForm): PlanInput | string`, which returns the sentence to show when a field is wrong, and `fromPlan(plan: Plan): PlanForm`. `PlanForm` holds every field as the text typed: `key, name, description, price, currency, apps, domains, mailboxes, mailStorageMb, vcpu, memoryMb, diskMb, order`.

Rules of `toInput`:
- `price` is in whole units: "9.99" gives `price_cents: 999` (`Math.round(Number(price) * 100)`), "29" gives 2900. `vcpu` "0.5" gives `cpu_millicores: 500`.
- Every number field must be a number that is 0 or more, and whole for everything except `price` and `vcpu`: otherwise "{Label} must be a number, 0 or more." or "{Label} must be a whole number."
- `key` must match `^[a-z0-9][a-z0-9-]*$`: otherwise "The key may hold small letters, digits and dashes." `name` can't be empty: "Give the plan a name."
- `currency` is trimmed and lower-cased, and is "usd" when empty.

Exact copy:
- Heading "Plans". Text: "What a team gets and what it costs. Limits are checked when a team adds something."
- List named "Plans", in `sort_order`. A row: name, key, price with `formatUsd(price_cents / 100)` when the currency is usd and "{amount} {CURRENCY}" otherwise, then "{max_apps} apps, {max_domains} domains, {max_mailboxes} mailboxes". An archived plan says "Archived" and has no buttons.
- Buttons per row: "Change" and "Archive". Above the list: "New plan".
- Form labels: Key (only on a new plan), Name, Description, Price, Currency, Apps, Domains, Mailboxes, Mail storage (MB), vCPU, Memory (MB), Disk (MB), Order in lists. Buttons "Save" and "Cancel".
- Confirm before Archive: title "Archive {name}?", text "It can't be brought back here.", button "Archive".
- Toasts: "{name} added", "{name} saved", "{name} archived".
- Empty: "No plans yet. Add one so that new teams have limits."

Requests: `GET /plans?include_archived=true`, `POST /plans` with the whole `PlanInput`, `PATCH /plans/{id}` with the `PlanInput` without `key`, `POST /plans/{id}/archive`.

- [ ] **Step 1: Write the failing tests.** `numbers.test.ts`:

```ts
it("turns what was typed into what the backend keeps", () => {
  expect(toInput({ ...fromPlan(STARTER), price: "9.99", vcpu: "0.5" })).toMatchObject({ price_cents: 999, cpu_millicores: 500 })
})
it.each([
  [{ apps: "three" }, "Apps must be a number, 0 or more."],
  [{ domains: "-1" }, "Domains must be a number, 0 or more."],
  [{ memoryMb: "1.5" }, "Memory (MB) must be a whole number."],
  [{ key: "Big Plan" }, "The key may hold small letters, digits and dashes."],
  [{ name: " " }, "Give the plan a name."],
])("refuses %o", (change, sentence) => expect(toInput({ ...fromPlan(STARTER), ...change })).toBe(sentence))
```

`plans.test.tsx`: the list shows "Starter", "Pro" and "Legacy" with "Archived" on the last and no "Change Legacy" button; "New plan" filled with key `team`, name `Team`, price `49` and the other numbers, then Save, calls `client("/plans", { method: "POST", body: expect.objectContaining({ key: "team", price_cents: 4900 }) })`; "Change Starter" with Apps set to `5` calls `client("/plans/{starter id}", { method: "PATCH", body: expect.objectContaining({ max_apps: 5 }) })` and its body has no `key`; a wrong field shows its sentence and calls nothing; Archive asks first. In `tests/test_plugin_state.py`, `test_plans_leave_platform_admin_when_usage_is_off`: with usage switched off for the platform, `items(tenant, "platform_admin")["admin_sections"]` has no key starting with `usage.` and still has `core.teams`; with it on, `usage.plans` is there.

- [ ] **Step 2: Run them.** `pnpm --dir apps/console exec vitest run src/plugins/usage/plans.test.tsx src/plugins/usage/numbers.test.ts` and `.venv/bin/python -m pytest tests/test_plugin_state.py -q -k usage`. Expected: FAIL.

- [ ] **Step 3: Implement** the manifest item, the snapshot, `numbers.ts`, the three components and the registration (`admin_sections: { "usage.plans": PlansScreen }`).

- [ ] **Step 4: Run them again,** plus `src/plugins/registry.test.ts`. Expected: PASS.

- [ ] **Step 5: Commit.** `git commit -m "feat: plans in the console's platform admin"`

### Task 6: AI credits

**Files:**
- Create: `apps/console/src/plugins/usage/credits-screen.tsx`, `apps/console/src/plugins/usage/credits-manager.tsx`
- Modify: `app/modules/billing/plugin.py` (add `Item("usage.ai-credits", "AI credits", 50)`), `apps/console/src/plugins/usage/index.ts`, `apps/console/src/plugins/usage/numbers.ts`, `apps/console/src/sample/manifests.json`
- Test: `apps/console/src/plugins/usage/credits.test.tsx`, `apps/console/src/plugins/usage/numbers.test.ts`

**Interfaces:**
- Consumes: `TeamCredit`, `formatUsd` (Task 2).
- Produces, in `numbers.ts`: `dollarsOf(typed: string): number | null`, the amount when `typed` is a number above 0 with at most two decimals, else `null`.

Exact copy:
- Heading "AI credits". Text: "Credit each team has paid for, and what it used in the last 30 days. Add credit after a team has paid."
- List named "Teams' credit". A row: team name, "Balance {formatUsd}", "Spent in 30 days {formatUsd}", "{n} calls", a field labelled "Credit to add to {team name}, in dollars" and a button "Add credit" with `aria-label` "Add credit to {team name}".
- Wrong amount: "Type an amount above 0, in dollars and cents." Nothing is sent.
- Confirm: title "Add {formatUsd(amount)} to {team name}?", text "The team can spend it at once. It can't be taken back here.", button "Add credit".
- Toast: "{team name} now has {formatUsd(new balance)}", with the balance from the answer's `balance_usd`.
- Empty: "No team has AI credit yet. Teams appear here once they exist."

Request: `POST /billing/credits` with `{ tenant_id, amount_usd }`.

- [ ] **Step 1: Write the failing tests.** In `numbers.test.ts`: `dollarsOf("25")` is 25, `dollarsOf("12.34")` is 12.34, and `"0"`, `"-5"`, `"abc"`, `""`, `"12.345"` all give `null`. In `credits.test.tsx`: the three sample rows show their balances ("$42.50", "$0.00", "$3.10"); typing `12.345` for Harbor Cafe and pressing its button shows the sentence and calls nothing; typing `25`, pressing the button and confirming "Add $25.00 to Harbor Cafe?" calls `client("/billing/credits", { method: "POST", body: { tenant_id: HARBOR_ID, amount_usd: 25 } })`, shows "Harbor Cafe now has $25.00" and refreshes.

- [ ] **Step 2: Run them.** `pnpm --dir apps/console exec vitest run src/plugins/usage/credits.test.tsx src/plugins/usage/numbers.test.ts`. Expected: FAIL.

- [ ] **Step 3: Implement** the manifest item, the snapshot, `dollarsOf`, the two components and the registration.

- [ ] **Step 4: Run them again,** plus `src/plugins/registry.test.ts` and `tests/test_plugin_state.py`. Expected: PASS.

- [ ] **Step 5: Commit.** `git commit -m "feat: AI credits in the console's platform admin"`

### Task 7: Audit log, with a file to download

**Files:**
- Create: `apps/console/src/plugins/core/platform/audit-screen.tsx`, `apps/console/src/plugins/core/platform/audit-list.tsx`, `apps/console/src/app/api/audit-export/route.ts`
- Modify: `app/modules/core/plugin.py` (`Item("core.audit-log", "Audit log", 60)`), `apps/console/src/plugins/core/index.ts`, `apps/console/src/lib/backend.ts`, `apps/console/src/sample/platform.ts`, `apps/console/src/sample/manifests.json`
- Test: `apps/console/src/plugins/core/platform/audit.test.tsx`, `apps/console/src/app/api/audit-export/route.test.ts`, `apps/console/src/lib/backend.test.ts`

**Interfaces:**
- Consumes: `AuditPage`, `AuditEvent` (Task 2), `formatDayTime` from `@/lib/format`.
- Produces: `AuditScreen` (server component); `AuditList({ first }: { first: AuditPage })` (client); in `lib/backend.ts`, `callBackendText(path: string, token: string): Promise<{ status: number; text: string }>` with the same base address, headers and time limit as `callBackend`, and `Accept: text/csv`; in `sample/platform.ts`, `auditCsv(p: SamplePlatform, action: string, actor: string): string` with the header `created_at,actor_email,action,target,details,team`.
- `GET /api/audit-export?action=&actor=` answers the file: `Content-Type: text/csv; charset=utf-8` and `Content-Disposition: attachment; filename="audit-log.csv"`. Without a session it answers 401, and a refusal of the backend keeps its status. The screens' addresses for it carry only `action` and `actor`.

Exact copy:
- Heading "Audit log". Text: "Every recorded change on the platform, newest first."
- Two fields, "Action" (placeholder "tenant.approve") and "Person" (placeholder "name@example.com"), a button "Filter" and, when a filter is set, "Clear".
- Under them: "{total} events" (or "1 event") and a link "Download as CSV" to `/api/audit-export` with the current filter.
- The list is named "Events". A row: day and time, `actor_email`, the team's name or "No team", then `action` in a code font, `target`, and `details` when there are any.
- "Show older" while fewer than `total` are shown. It asks for `offset = events shown`, `limit = 50`.
- Empty without a filter: "Nothing has been recorded yet." With one: "No events match. Clear the filter to see all of them."

The first page is `GET /audit?limit=50`. The section's screen gets no search parameters (`Screens.admin_sections` are components without props), so the filter and "Show older" ask `api` from `@/lib/api-client` in the browser, as `activity-list.tsx` does. The address they ask is `/audit?` with `limit`, `offset`, `action`, `actor` in this order, the last two only when set.

- [ ] **Step 1: Write the failing tests.** `audit.test.tsx`:

```tsx
it("lists events with their team, and filters them", async () => {
  await admin("audit-log")
  const events = () => within(screen.getByRole("list", { name: "Events" })).getAllByRole("listitem")
  expect(screen.getByText("50 events")).toBeInTheDocument()
  expect(events()[0]).toHaveTextContent("tenant.approve")
  expect(events()[0]).toHaveTextContent("No team")
  await userEvent.type(screen.getByLabelText("Person"), "ada")
  await userEvent.click(screen.getByRole("button", { name: "Filter" }))
  expect(client).toHaveBeenCalledWith("/audit?limit=50&offset=0&actor=ada")
  await waitFor(() => expect(events().every((li) => li.textContent?.includes("ada@northlight.example"))).toBe(true))
  expect(screen.getByRole("link", { name: "Download as CSV" })).toHaveAttribute("href", "/api/audit-export?actor=ada")
})
it("says so when nothing matches", async () => {
  await admin("audit-log")
  await userEvent.type(screen.getByLabelText("Action"), "no.such")
  await userEvent.click(screen.getByRole("button", { name: "Filter" }))
  expect(await screen.findByText("No events match. Clear the filter to see all of them.")).toBeInTheDocument()
  expect(screen.getByText("0 events")).toBeInTheDocument()
})
it("shows older ones on request", async () => {
  render(<AuditList first={(await server("/audit?limit=20")) as AuditPage} />)
  await userEvent.click(screen.getByRole("button", { name: "Show older" }))
  expect(client).toHaveBeenCalledWith("/audit?limit=50&offset=20")
  await waitFor(() => expect(within(screen.getByRole("list", { name: "Events" })).getAllByRole("listitem")).toHaveLength(50))
  expect(screen.queryByRole("button", { name: "Show older" })).not.toBeInTheDocument()
})
``` `route.test.ts`: in sample mode `GET` answers 200, the two headers above and a body whose first line is the CSV header; with `?actor=ada` every other line holds `ada@northlight.example`; against a backend with no session cookie it answers 401. `backend.test.ts`: `callBackendText` sends `Authorization: Bearer {token}` and returns the text unparsed.

- [ ] **Step 2: Run them.** `pnpm --dir apps/console exec vitest run src/plugins/core/platform/audit.test.tsx src/app/api/audit-export src/lib/backend.test.ts`. Expected: FAIL.

- [ ] **Step 3: Implement** the manifest item, the snapshot, the screen, the list, `callBackendText`, `auditCsv` and the route. The route reads the session as `src/lib/api-server.ts` does and chooses the sample the same way (`usesSampleData()`).

- [ ] **Step 4: Run them again,** plus `src/plugins/registry.test.ts`. Expected: PASS.

- [ ] **Step 5: Commit.** `git commit -m "feat: the audit log in the console's platform admin"`

### Task 8: Both halves together, and the words about it

**Files:**
- Create: `apps/console/e2e-real/platform.spec.ts`
- Modify: `apps/console/README.md`, `CLAUDE.md` (the `apps/console/` paragraph), `docs/superpowers/specs/2026-12-15-project-first-console-design.md` ("Calls made while writing this": one line for the decisions above)

**Interfaces:**
- Consumes: `test`, `expect`, `signIn`, `PLATFORM_ADMIN` and the `team` fixture from `e2e-real/start.ts`. The fixture's team is named "Acme" and is active.

- [ ] **Step 1: Write the test.**

```ts
test("a platform admin suspends a team and finds it in the audit log", async ({ page, team }) => {
  await page.goto("/admin")
  await signIn(page, PLATFORM_ADMIN)
  await expect(page).toHaveURL("/admin/overview")
  await expect(page.getByRole("region", { name: "Health" })).toBeVisible()
  await page.getByRole("link", { name: "Teams", exact: true }).click()
  const row = page.getByRole("list", { name: "Teams" }).getByRole("listitem").filter({ hasText: team.slug })
  await row.getByRole("button", { name: "Suspend Acme" }).click()
  await page.getByRole("alertdialog", { name: "Suspend Acme?" }).getByRole("button", { name: "Suspend" }).click()
  await expect(row.getByText("Suspended")).toBeVisible()
  await page.getByRole("link", { name: "Audit log" }).click()
  await page.getByLabel("Action").fill("tenant.suspend")
  await page.getByRole("button", { name: "Filter" }).click()
  await expect(page.getByRole("list", { name: "Events" }).getByRole("listitem").filter({ hasText: team.slug })).toBeVisible()
  const file = await page.request.get("/api/audit-export?action=tenant.suspend")
  expect(file.headers()["content-type"]).toContain("text/csv")
  expect(await file.text()).toContain(team.slug)
})
test("a team's owner has no platform admin", async ({ page, team }) => {
  await page.goto("/admin/teams")
  await signIn(page, team.owner)
  await expect(page.getByText(/platform admins/i)).toBeVisible()
  await expect(page.getByRole("list", { name: "Teams" })).toHaveCount(0)
})
```

Other tests' teams are also named "Acme", so every row is found by its slug.

- [ ] **Step 2: Run it.** `pnpm --dir apps/console test:real`. Expected: the two new tests PASS with the others. A failure here is a difference between the sample and the real backend: fix the sample and the screen, not the test.

- [ ] **Step 3: Write the words.** In `apps/console/README.md` and `CLAUDE.md`, say that Platform admin (overview, teams, admins, plans, AI credits, audit log) is in the console and that the old dashboard's `/super-admin`, `/tenants`, `/admin`, `/plans`, `/credits` and `/audit` are no longer needed for it. Add the decisions to the spec's list.

- [ ] **Step 4: Run every check, one at a time.** `.venv/bin/python -m ruff check .`, `.venv/bin/python -m pytest -q`, `pnpm console:check`, `pnpm web:check`. Expected: all green. Then look at the six sections on sample data in a browser (`TETRA_SAMPLE_DATA=1`, the `console-sample` preview) at full width and at 375 px, and tab through Teams and Plans by keyboard.

- [ ] **Step 5: Commit.** `git commit -m "test: platform admin against a real backend"`

## Not in this plan

- Making a team or a platform admin from the console, and moving a team to another plan. The backend has no endpoint for the last two.
- Pricing rules and the charge ledger, which stay in the CLI.
- Removing the old dashboard's admin pages. That is stage 5.
- The backend saving a change only after it has answered, which made the invite test fail on PR #56. The screens here change something and then read it again, as every other screen does. It gets its own fix.
