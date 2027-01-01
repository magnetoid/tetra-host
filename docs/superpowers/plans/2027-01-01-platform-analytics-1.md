# Platform analytics, step 1: more from the log we read

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Analytics shows, for all of a team's apps and for one, how everything changed, and by page, source, country, device, robot and speed, for up to a year.

**Architecture:** `counting.py` reads four more things from each line. Every night finished days become sums (`analytics_days`, `analytics_sums`); a report adds those to what is still kept one by one. One `Report` answers the team's page, an app's tab, CSV, `tetra` and AI apps.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic; Next.js 16, shadcn/ui, Recharts 3 (MIT), Radix Tabs.

**Spec:** `docs/superpowers/specs/2027-01-01-platform-analytics-design.md` (its order, step 1 only)

## Global Constraints

- No script on anybody's site, no cookie. A visitor's address and browser are read and never kept or logged.
- "Do not track" is respected as today. A visitor is known for one day (UTC) only.
- Sums are kept 365 days, single page views at most 90.
- Unknown is said, never shown as 0. No comparison where the time before isn't wholly kept.
- SQLite 3.26 and PostgreSQL 17: no `FILTER`, `NULLS FIRST`, `RETURNING`, nor over 999 parameters. Python 3.11.
- All stays in the `analytics` plugin; endpoints behind `require_plugin("analytics")`; each read limited to the asking team.
- Interface: plain words, sentence case, no em dashes, "account" or "team". Light, dark and phone.
- shadcn/ui elements go in `apps/console/src/components/ui/`, in this console's colours (`--chart-1` to `--chart-6`).
- DB-IP Lite is CC BY 4.0: pages that show countries carry a link "IP Geolocation by DB-IP" to https://db-ip.com.

## Decisions of this plan

- **Narrowing** to a source, country, device or page reads single page views, so it works up to 90 days. Requests, robots and speed have no visitor and are left out of a narrowed page, which says so. Narrowing to a project always works.
- **Speed** is told as a step ("Under 300 ms"), since only steps are kept.
- **Country** is Cloudflare's `CF-IPCountry` when the line also has `CF-Connecting-IP`; else our file.
- **Visitors of a longer time** are the sum of each day's, which is exact, because nobody is known for two days.

## Review Focus

1. A day whose page views are half deleted must not be summed again and shrink: deletion goes by whole days.
2. The panel was off at night, or read a backlog after the sums were made: the day is summed again, never twice.
3. Lines and rows from before this change (no duration, country or steps): "Unknown", no wrong speed, no crash.
4. Thousands of invented addresses, robot names or sources in an hour: bounded rows, the rest together as "Other".
5. A download or a live connection of an hour: isn't a "slow answer".

## Files

| File | Holds |
|---|---|
| `app/modules/analytics/reading.py` (new, from `counting.py`) | `Hit`, `read_line` and what a line says |
| `app/modules/analytics/countries.py` (new) | `country_of(address)` |
| `app/modules/analytics/robots.py` (new) | `robot_name(agent)` |
| `app/modules/analytics/open_data/{countries.bin,robots.json,NOTICE.md}` (new) | The open data |
| `scripts/make-analytics-data.py` (new) | Makes both files from the downloads |
| `app/modules/analytics/summing.py` (new) | Nightly sums, deleting what is old |
| `app/modules/analytics/report.py` (new) | `Report` of some sites over a span |
| `app/models/analytics.py`, `alembic/versions/0034_analytics_sums.py` | Tables |
| `app/modules/analytics/{api,schemas,service,plugin}.py` | Endpoints, settings |
| `tetra_cli/{client.py,commands/monitoring.py,tools/monitoring.py}` | CLI and AI tools |
| `apps/console/src/components/ui/{chart,tabs}.tsx` (new) | shadcn/ui |
| `apps/console/src/plugins/analytics/{report-view,visitors-chart,parts,stat-cards}.tsx` (new) | Shared by page and tab |
| `apps/console/src/sample/analytics.ts` (new) | The sample's answers, out of `backend.ts` |

---

### Task 1: What a line says more

**Files:** Create `reading.py`, `countries.py`, `robots.py`, `data/`, `scripts/make-analytics-data.py`, `tests/test_analytics_reading.py`. Modify `counting.py` (imports `Hit`, `read_line`).

**Interfaces, produces:**
- `Hit` gains `country: str` (two capitals, or ""), `device: str` ("phone", "tablet", "computer", or ""), `robot_name: str` ("" for people), `milliseconds: int | None`.
- `country_of(address: str) -> str`; `robot_name(agent: str) -> str`; `device_of(agent: str) -> str`.

- [ ] **Step 1: Failing tests**

```python
@pytest.mark.parametrize("address, country", [
    ("8.8.8.8", "US"), ("2001:4860:4860::8888", "US"), ("10.0.0.1", ""), ("127.0.0.1", ""), ("nonsense", ""), ("", ""),
])
def test_the_country_of_an_address(address, country): assert country_of(address) == country

@pytest.mark.parametrize("agent, name", [
    ("Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)", "Googlebot"),
    ("Mozilla/5.0 AppleWebKit/537.36 (compatible; GPTBot/1.2; +https://openai.com/gptbot)", "GPTBot"),
    ("ClaudeBot/1.0", "ClaudeBot"), ("curl/8.5.0", "curl"), ("somebodys-crawler/1", "Other"), ("", "Without a name"),
])
def test_a_robot_has_a_name(agent, name): assert robot_name(agent) == name

def test_cloudflares_country_only_beside_its_address():
    assert line({"Cf-Ipcountry": ["RS"], "Cf-Connecting-Ip": ["8.8.8.8"]}).country == "RS"
    assert line({"Cf-Ipcountry": ["RS"]}, remote_ip="8.8.8.8").country == "US"
    assert line({"Cf-Ipcountry": ["<b>"], "Cf-Connecting-Ip": ["8.8.8.8"]}).country == "US"

def test_how_long_it_took():
    assert line(duration=0.1404).milliseconds == 140
    assert line().milliseconds is None                 # a line without it
    assert line(duration=3600, status=101).milliseconds is None
    assert line(duration=900, size=60_000_000).milliseconds is None   # a download
```
  Also `device_of` for an iPhone, an iPad, an Android phone, an Android tablet, Windows, and "".
- [ ] **Step 2:** `pytest -q tests/test_analytics_reading.py`. Expected: fails on import.
- [ ] **Step 3: `scripts/make-analytics-data.py COUNTRIES.csv.gz ROBOTS.json`.** `countries.bin`: neighbours of one country are merged; then the number of IPv4 ranges (4 bytes), their starts (4 bytes each, sorted) and countries (2 bytes each), and the same for IPv6 with the first 8 bytes of an address. A range of no country has two spaces. `robots.json`: a list of `[pattern, name]`, AI robots first. Run it once with this month's DB-IP Lite (last month's while it isn't out) and `monperrus/crawler-user-agents`; write source, date, licence and how to renew into `NOTICE.md`. `countries.bin` stays under 6 MB.
- [ ] **Step 4: The three functions.** `country_of` opens the file once with `mmap` and searches by halves; it never raises. `robot_name` keeps the last 2048 answers (`lru_cache`). An agent counts as a robot when today's `_ROBOT` or the list says so. A download is over 10 MB.
- [ ] **Step 5:** The new tests and `tests/test_analytics_counting.py` pass.
- [ ] **Step 6: Commit** `feat(analytics): a line of the log says country, device, robot and time taken`

### Task 2: Kept, added up each night, deleted after a year

**Files:** Modify `app/models/analytics.py`, `app/models/__init__.py`, `counting.py`, `plugin.py`, `app/services/{scheduler,deployment_history}.py`. Create `0034_analytics_sums.py`, `summing.py`, `tests/test_analytics_summing.py`.

**Interfaces, produces:**
- `PageView.country: String(2)`, `PageView.device: String(10)`, both "" by default.
- `AppRequests.ms_100, ms_300, ms_1000, ms_3000, ms_more: BigInteger`, 0 by default.
- `AnalyticsDay(site_id, day, pageviews, visitors, visits, bounces, seconds)`, key `(site_id, day)`, `day` in days since 1970.
- `AnalyticsSum(site_id, hour, kind, name, count)`, key of the first four; kinds `page`, `source`, `country`, `device` (made at night, at the day's first hour), `robot` and `failed` (path of an answer from 400 up; added while counting, by hour).
- `async add_up_days() -> int` (site days written), `async delete_old() -> int`; the scheduler calls both at 03:17, adding up first.
- `SUMS_DAYS = 365`, `KEEP_DAYS = 90`, `NAMES = 200`, `OTHER = "Other"`.

- [ ] **Step 1: Failing tests**, with the `router` fixture of `test_analytics_counting.py`:
  - `test_a_finished_day_is_added_up`: 3 pages by 2 visitors yesterday give `AnalyticsDay(pageviews=3, visitors=2, visits=2, bounces=1)` and their pages, sources (counted in visits), countries and devices; today has no row.
  - `test_adding_up_twice_changes_nothing`, `test_a_page_that_came_late_is_added`.
  - `test_a_day_that_is_half_old_is_kept_whole`: after `delete_old()` and `add_up_days()` at 12:00 on day 91, no `AnalyticsDay` got smaller.
  - `test_only_the_largest_names_stay`: 5000 addresses that failed in an hour give at most 201 rows after the night, `Other` holds the rest, and their counts add up to 5000. While counting at most 1000 names an hour are written, the rest to `Other`.
  - `test_a_year`: a sum of 364 days ago stays, one of 366 goes; a team that keeps 30 days has neither.
  - `test_speed_goes_into_steps`: 99, 100, 299, 2999 and 3000 ms give `1, 2, 0, 1, 1`.
  - `test_an_app_that_is_removed_takes_its_sums_with_it`; the same after moving from 0033 to 0034 with rows in the tables.
- [ ] **Step 2:** Run. Expected: fails on the missing tables.
- [ ] **Step 3: Migration and models.** Additive, with server defaults, so the version before still runs beside it.
- [ ] **Step 4: Counting and `summing.py`.** A day is added up when it is over and its number of page views isn't `AnalyticsDay.pageviews`; its four kinds are then replaced, all in one transaction a site. `robot` and `failed` hours older than 8 days move to their day's first hour. Setting `keep_days`: choices 30, 60, 90 and 365 ("A year"), usual 365, with the help "Older ones are deleted every night. Single visits go after 90 days at the latest."
- [ ] **Step 5:** New tests, `test_analytics_counting.py`, the migration tests and `tests/test_plugin_manifests.py` (snapshot renewed) pass, on SQLite and on PostgreSQL.
- [ ] **Step 6: Commit** `feat(analytics): finished days are added up and kept for a year`

### Task 3: One report

**Files:** Create `report.py`, `tests/test_analytics_report.py`. Modify `service.py`, `api.py`, `schemas.py`, `tests/test_plugin_guards.py`, the OpenAPI snapshot.

**Interfaces:**
- Consumes Task 2's tables, and `Span`, whose periods gain `"12m"` (365 days).
- Produces `async report(session, sites: list[str], span: Span, only: Only = Only()) -> Report`, `Only(page="", source="", country="", device="")`.
- `ReportOut`: `period`, `counted`, `narrowed`, `now: TotalsOut`, `before: TotalsOut | None`, `days: [DayOut]`, `beforeDays: [DayOut] | null`, `online: int` (visitors of the last 5 minutes), `pages`, `sources`, `countries`, `devices`, `robots`, `failed`: `[CountOut]` of at most 50.
- `TotalsOut`: today's numbers plus `typical: str | None`, one of "100", "300", "1000", "3000", "more"; `requests`, `robots`, `failed`, `bytes` and `typical` are null when narrowed.
- `GET /api/v1/console/analytics/report?period&project&page&source&country&device`, the same with `.csv` after `report` (columns `part,name,count`), `GET /api/v1/console/projects/{slug}/analytics/report?env&app&…`. An unknown project is 404. Narrowing with `12m` is 422 "Choose at most 90 days to narrow it down."
- `/console/analytics`, `/console/projects/{slug}/analytics` and `/apps/{project}/analytics` stay as they are, and take `12m`.

- [ ] **Step 1: Failing tests:** sums plus today equal what single views say for 7 days; `before` is null when kept for less than twice the period, and never for `12m`; narrowing by each of the four, and by two together; "(direct)" as a source; old rows come as country ""; median of the steps, and null when all are 0; another team's project is 404 and its sites are in no number; a CSV cell that begins with `=`, `+`, `-` or `@` gets `'` in front; the cached answer of one team isn't another's.
- [ ] **Step 2:** Run. Expected: fails on import.
- [ ] **Step 3: Implement.** The 24 hours and today read `PageView`; finished days read the sums, or `PageView` while a day has no sum yet. Sites go into queries in groups of 500. Answers go through `kept_when_slow` with team, period, project and narrowing in the key.
- [ ] **Step 4:** New tests, `test_console_analytics.py`, `test_analytics_api.py`, guards and snapshot pass, on both databases.
- [ ] **Step 5: Measure** with `scratchpad/measure.py`: 30 sites, 90 days, a million page views, on SQLite: a report for 90 days in under 1 second after adding up. Write the number into the commit.
- [ ] **Step 6: Commit** `feat(analytics): one report for a team or an app`

### Task 4: `tetra` and AI apps

**Files:** Modify the three `tetra_cli` files, `tests/test_cli.py`, the MCP tests.

- [ ] **Step 1: Failing tests:** `tetra analytics --period 12m`; `tetra analytics --by country` prints that part (choices `page`, `source`, `country`, `device`, `robot`, `failed`); `tetra analytics shop --by robot`; `--csv` writes the CSV to the output; `+8%` after a number that has a before, nothing when it has none. The AI tool `analytics` takes `by` and `project`, and is still read only.
- [ ] **Step 2:** Run. Expected: fails on the unknown option.
- [ ] **Step 3: Implement** `Client.analytics_report(project: str = "", app: str = "", period: str = "7d", **only)`.
- [ ] **Step 4:** Tests pass. **Commit** `feat(cli): analytics by page, source, country, device and robot`

### Task 5: The team's page, with shadcn/ui

**Files:** Create `ui/chart.tsx`, `ui/tabs.tsx`, the four files of the plugin, `sample/analytics.ts`, `report-view.test.tsx`, `e2e/analytics.spec.ts`. Modify `analytics-page.tsx`, `contract/analytics.ts`, `sample/backend.ts`, `package.json`.

**Interfaces, produces:** `<ReportView report={Report} href={string} period={…} only={…} />` (server), `<VisitorsChart days before period />` (client, loaded with `next/dynamic`, so no other page gets Recharts), `<Parts report href show />`, `change(now, before): string | null`.

- [ ] **Step 1:** Add `recharts` and `@radix-ui/react-tabs`. Take `chart` and `tabs` from the shadcn registry and fit them to this console's tokens. Read `node_modules/next/dist/docs/` on dynamic imports first, and the `dataviz` skill.
- [ ] **Step 2: Failing tests:** `change(108, 100)` is "+8%", `change(5, 0)` and `change(5, null)` are null; a null number shows "Unknown"; a country shows its name (`Intl.DisplayNames`), "" shows "Unknown"; each row links to the narrowed page and a badge with "×" takes it off; "12 months" isn't offered while narrowed; the link to DB-IP is under Countries; an empty account sees today's empty text.
- [ ] **Step 3: Build, from top to bottom:**
  1. Title, a badge "4 online now", the period, and a menu with "Download as CSV".
  2. Five cards (`Card`): Visitors, Page views, Requests, Failed, Typical answer; each with its change in a `Badge`, with words for screen readers.
  3. A card with an area chart (`ChartContainer`, `accessibilityLayer`): this period filled, the one before as a thin dashed line, both in the tooltip; a switch between Visits, Page views and Requests. The numbers also as a table for screen readers.
  4. A card with `Tabs`: Projects (today's list), Pages, Sources, Countries, Devices, Robots, Failed. Rows with a bar behind, count and share. The open tab is in the address (`show=`).
  Motion only through what `motion.spec.ts` allows, and none with "reduce motion".
- [ ] **Step 4:** The sample answers the same endpoints, with a site that has robots, one without visitors and one with failures.
- [ ] **Step 5:** `analytics.spec.ts` (change period, open Countries, narrow, take it off) and `quality.spec.ts` pass in light, dark and phone. Look at the pictures of all three.
- [ ] **Step 6:** `typecheck`, `eslint .`, `vitest`. **Commit** `feat(console): Analytics with changes, a chart, and parts by country, source and robot`

### Task 6: An app's tab

**Files:** Modify `analytics-tab.tsx`, its test, `e2e/quality.spec.ts`.

- [ ] **Step 1: Failing tests:** the tab shows the same cards, chart and parts for the chosen app, without Projects; `Failed` lists addresses; "Left after one page" and "Average visit" are still there; Cloudflare's numbers and both "nothing yet" texts stay as they are.
- [ ] **Step 2:** Use `ReportView`; `DayChart` and `Ranking` go. **Step 3:** Tests pass. **Commit** `feat(console): an app's Analytics shows the same parts`

### Task 7: Written down and checked whole

- [ ] **Step 1:** ADR 0034 (log only, sums for a year, open data and its licences), `docs/OPERATIONS.md` (renewing the two files, what is kept how long), `CLAUDE.md`, `apps/console/README.md`.
- [ ] **Step 2:** One real day of a router's log, read on this computer and deleted after: our numbers against GoAccess without robots. Differences explained in `docs/OPERATIONS.md`, without names of sites. Reading the log on the server changes nothing there.
- [ ] **Step 3:** `ruff check .`, the whole backend suite in four parts, `pnpm console:check`, `test:real` with a report in it. All pass.
- [ ] **Step 4:** Independent review of the branch, one pass of fixes. **Commit** `docs(analytics): what is counted, kept and where the data is from`
