# Numbers and graphs on Projects. Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Projects shows visitors, requests, memory and disk of all projects together, and visitors, memory and processor of each, with a line where there is one.

**Architecture:** A new place in the manifests, `project_numbers`. Each item is one column of the list and up to two totals above it. A plugin gives the panel a `NumberSource`: where to read, and how to turn that into plain data. `ProjectsScreen` starts the reading on the server and hands promises to the list, which is a client component, so the list shows at once.

**Tech Stack:** FastAPI, Pydantic, Next.js 16, React 19, vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-31-projects-numbers-design.md`

## Global Constraints

- Branch `projects-numbers` from fresh `origin/main`, in a worktree of its own: the marketplace isn't merged. A pull request of its own; opening, merging and deploying each need the owner's yes.
- No database change, nothing new is measured, no new endpoint, no chart library.
- Unknown is a dash, never 0. A real 0 is shown as 0.
- Periods: 24 hours, 7 days (usual), 30 days. Sort: name (usual), visitors, memory. Both are in the address, and the usual one is left out.
- Interface text: plain words, sentence case, no em dashes. No file outside `src/plugins/` imports a plugin, and the core names none.
- The sample backend answers the same as the real one.
- On a phone: totals two by two, a row says its numbers in one line of text, no line graphs in rows.

## Review Focus

- One of the two can't be read: the list and the other column stay, and the page says what is missing. (Task 2)
- A project with only a database, or whose apps were never counted: a dash for visitors, and it sorts last. (Task 2)
- A project that was made after the numbers were read: a dash, no crash. (Task 2)
- The list reads itself again every 30 seconds: numbers and the chosen order don't jump or blink. (Task 3)
- A member of a team, and a team with 50 projects: every number is of that team only, and the page doesn't get slow. (Tasks 1 and 3)

---

### Task 1: The place, and the requests of each day

**Files:**
- Modify: `app/plugins.py` (`Contributes`, after `use_cards`), `app/modules/core/api.py` (`PluginItemsOut`), `app/modules/analytics/plugin.py`, `app/modules/billing/plugin.py`, `app/modules/analytics/api.py` (`ProjectVisitorsOut`, `api_console_all_analytics`)
- Modify: `apps/console/src/contract/{plugins,analytics}.ts`, `apps/console/src/sample/backend.ts` (`allVisitors`), `apps/console/src/plugins/core/panel-map.tsx`
- Regenerate: `apps/console/src/sample/manifests.json`, `tests/snapshots/` (with `UPDATE_SNAPSHOTS=1`)
- Test: `tests/test_console_analytics.py`, `tests/test_plugins_api.py`

**Interfaces:**
- Produces:
  - `Contributes.project_numbers: tuple[Item, ...] = ()`, and `"project_numbers"` in `PLACES` of the contract and as "Numbers on Projects" in the panel's map
  - `Item("analytics.visitors", "Visitors", 10)` and `Item("usage.memory", "Memory", 20)` there
  - `ProjectVisitorsOut.requests_by: list[int]`, `requestsBy: number[]` in the contract: one of each hour or day, added up over its apps in production

- [ ] **Step 1: Failing tests.** In `test_console_analytics.py`, the answer for all apps gets `requests_by` (camelCase as the other fields are sent): `[0] * 7` for `new`, and for `shop` seven numbers whose sum is its `requests` (18); with `?period=24h` it has 24. In `test_plugins_api.py`: `items["project_numbers"]` holds `analytics.visitors` and `usage.memory` in this order, and only the second when Analytics is off.
- [ ] **Step 2:** Run `zsh $S/one.sh 1 tests/test_console_analytics.py tests/test_plugins_api.py`. Expected: FAIL, the key is missing.
- [ ] **Step 3:** Add the place, the two items and `requests_by`, which adds up `Numbers.requests_by` as `days` does with `visits_by`. The sample does the same from `days[i].requests`.
- [ ] **Step 4:** Regenerate both snapshots. Run the two files, `tests/test_plugin_manifests.py`, `tests/test_openapi_snapshot.py`, `tests/test_plugin_guards.py`, then `pnpm -s typecheck`. Expected: PASS. The diff of the snapshots holds only the new place and field.
- [ ] **Step 5:** Commit `feat(projects): a place for numbers of plugins on Projects`.

### Task 2: What the plugins say, and the list

**Files:**
- Create: `apps/console/src/plugins/analytics/project-numbers.ts`, `apps/console/src/plugins/usage/project-numbers.ts`, a test beside each
- Create: `apps/console/src/components/project/number-source.ts` (the types and `readNumbers`), `apps/console/src/plugins/core/project-numbers.tsx` (`NumberTotals`, `NumberCell`)
- Modify: `apps/console/src/plugins/registry.ts`, `apps/console/src/lib/open-screen.ts`, `apps/console/src/plugins/{analytics,usage}/index.ts`, `apps/console/src/plugins/core/{projects-screen,project-list}.tsx`
- Test: `apps/console/src/plugins/core/projects-screen.test.tsx`

**Interfaces:**
- Consumes: Task 1's items and `requestsBy`.
- Produces, in `number-source.ts`:

```ts
export type Total = { name: string; value: string | null; line: (number | null)[]; label: string; href: string }
/** `sort` null: unknown. `phone` is how a row says it in a sentence, such as "820 MB of memory". */
export type RowNumber = { value: string; sort: number | null; note?: string; line?: number[]; label?: string; phone: string }
export type Numbers = { totals: Total[]; rows: Record<string, RowNumber> }  // rows by the project's slug
export type NumberSource<T> = {
  path(period: AnalyticsPeriod): string
  numbers(data: T, period: AnalyticsPeriod): Numbers
}
export type NumberColumn = { id: string; segment: string; label: string; numbers: Promise<Numbers | null> }  // null: couldn't be read
```

  - `numberSources(capabilities): { item: Item; source: NumberSource<unknown> }[]` in `open-screen.ts`, like `serviceSources`
  - `readNumbers(source, period): Promise<Numbers | null>`, which never rejects
  - `ProjectList` takes `columns: NumberColumn[]`, `period: AnalyticsPeriod`, `sort: string` besides what it takes now

- [ ] **Step 1: Failing tests of the two sources.**
  - Analytics: totals are "Visitors" (line: the visits of each day added up over projects, label "Visits per day, 7 days") and "Requests" (line: `requestsBy` added up), both to `/analytics` with the period. The row of a project with 1 visitor says "1 visitor" on a phone, and "2,104" in the column. A project none of whose apps is `counted` has no row. If that is so for all, both totals are null.
  - Usage: totals are "Memory" (`memory.average`, `memory.by`) and "Disk" (`disk.now`, `disk.by`), both to `/usage` with the period. The row says `size(memory)` with the note `cpus(cpu)`. Memory null: no row. Processor null: no note. Memory 0: "0 MB".
- [ ] **Step 2: Failing tests of the list** in `projects-screen.test.tsx`:
  - Four totals under the label "All projects", and in the row of Harbor Cafe its visitors and memory.
  - A project without a row in a column shows "–" with the text "Unknown" for a screen reader.
  - One column is null: its cells are dashes, "Visitors couldn't be read now." is shown, the other column is as usual.
  - While a promise is open, the names of all projects are there already.
  - `sort: "visitors"`: most first, unknown last, equal ones by name. `sort` of a column that isn't there: by name.
  - No columns: the page is as today, without totals, period and sort. No projects: the same.
  - Searching leaves the totals alone.
- [ ] **Step 3:** Run them. Expected: FAIL.
- [ ] **Step 4: Implement.** `ProjectsScreen` takes `MenuScreenProps`; it uses `usagePeriodOf(searchParams.period)`. Cells and totals read their promise with `use()` inside `Suspense`, with `Skeleton` meanwhile. The order needs numbers, so it changes once they are there. The columns in the grid come from `columns.length`, as a style. The period is `PeriodNav`, whose `href` holds the sort. Sort is the panel's `Select` named "Sort", which goes to the address with `router.replace`. The three texts under the list, the band and the problems stay.
- [ ] **Step 5:** `pnpm -s vitest run src/plugins src/lib --maxWorkers=2 --testTimeout=60000`, `pnpm -s typecheck`, `pnpm -s eslint .`. Expected: PASS and clean.
- [ ] **Step 6:** Commit `feat(projects): visitors, requests, memory and disk on Projects`.

### Task 3: In a browser, and with many numbers

**Files:**
- Create: `apps/console/e2e/projects.spec.ts`
- Modify: `apps/console/e2e/quality.spec.ts` if `/projects` isn't checked there with a sort and a period, `CLAUDE.md` (the list of places), `apps/console/README.md` (the same)

- [ ] **Step 1: Browser tests,** on a desk and on a phone in the dark, each with `expectGood`:
  - Choose 30 days and sort by memory: the address holds both, they stay after a reload and when the other one is changed, and the first row has the most.
  - A click on "Memory" above the list opens Usage with the same period. A click anywhere in a row opens the project.
  - On a phone nothing goes past the edge, and a row says "visitors" and "of memory" in one line.
  - Usage switched off by a platform admin: its column and totals are gone, Visitors stays.
- [ ] **Step 2: Nothing blinks.** With the clock moved on by 31 seconds, the row still shows its numbers at every moment while the page reads itself again: count the skeletons added meanwhile with a `MutationObserver`, expected 0.
- [ ] **Step 3: Speed.** A script in the scratchpad fills a trial SQLite database with 50 projects and 100,000 page views in 30 days and times both endpoints with `period=30d`, five times each. Expected: both under 300 ms at the median. If one is slower, the numbers are read again only every 5 minutes instead of every 30 seconds; write that down as a ruling.
- [ ] **Step 4:** Look at screenshots of a desk, a phone, light and dark. Then the whole suites: backend on SQLite, vitest, e2e, `test:real`.
- [ ] **Step 5:** Commit `test(projects): numbers in a browser, and docs`. One independent review of the branch, one pass of fixes. Then ask the owner about a pull request.
