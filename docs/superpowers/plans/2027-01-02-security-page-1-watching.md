# Security page, step 1: CrowdSec watches, nobody is blocked

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Security page that shows who attacks which app, found by CrowdSec in the router's log.

**Architecture:** A new plugin `crowdsec` (`app/modules/crowdsec/`) starts CrowdSec as a stack of the panel's own, sends it the
router's log each minute with the visitor's true address, and keeps the attacks it finds, one row for each app. The `security`
plugin gets the page; `crowdsec` adds its tab and card through two new places of the manifest.

**Tech Stack:** `crowdsecurity/crowdsec:v1.8.3`, FastAPI, SQLAlchemy, Next.js. No new packages.

**Spec:** `docs/superpowers/specs/2027-01-02-security-page-design.md` (step 1 of 4)

## Global Constraints

- The engine gets no Docker socket, no folder of the server and no public port. `DISABLE_ONLINE_API=true`. At most 512 MB.
- Nothing is blocked, and no button says it could be. The page says "Watching only".
- It is off until a platform admin starts it. Starting it on a live server is the owner's decision.
- A team sees attacks on its own apps and nothing of another's: not its paths, hosts or how many there were. One address can attack several teams at once.
- Owners and admins see addresses; members only numbers. Platform admins see the whole server.
- Attacks are kept 90 days, at most 50,000 a day.
- SQLite 3.26 and PostgreSQL; migration `0036_attacks` on `0035_popular_repos` (given a new parent if another one merges first).
- Text: plain words, sentence case, "account" or "team", no em dashes.

## Review Focus

1. A visitor writes somebody else's address into `Cf-Connecting-Ip` or `X-Forwarded-For`: the blame stays on who really asked.
2. One address tries the apps of two teams: each sees its own part only, in the list, the window, the numbers and the search.
3. CrowdSec is down or still starting: apps, Analytics and the scheduler go on; the page says nobody is watching; what was missed for up to an hour is sent later.
4. The panel restarts between reading attacks and saving how far it read: nothing is there twice.
5. The engine's data is deleted, so its numbers begin at 1 again: new attacks aren't taken for old ones.

---

### Task 1: What a line of the log says about who asked

**Files:** create `app/services/router_log.py`, `app/services/cloudflare_ranges.py`, `app/modules/crowdsec/lines.py`; change `analytics/counting.py`, `domains/state.py` to use the first two; test `tests/test_crowdsec_lines.py`.

**Interfaces:**
- `router_log.new_lines(engine, read_to: str) -> tuple[list[str], str]`: lines without Docker's time, and how far that is.
- `cloudflare_ranges.is_cloudflare(address: str) -> bool`
- `lines.for_engine(text: str) -> str | None`: the line as CrowdSec's Caddy parser reads it, with nothing else of the request.

- [ ] Tests: behind the web server the last of `X-Forwarded-For` counts; through Cloudflare `Cf-Connecting-Ip` does; the same header from elsewhere doesn't; an address of a private network, one that isn't an address, and other lines give None; no cookie, referer or `?…` is in the result.
- [ ] They fail; write it; they pass, with `test_analytics_counting.py`; commit.

### Task 2: The engine

**Files:** create `app/models/attack.py` (`AttackWatch`, `Attack`), `alembic/versions/0036_attacks.py`, `app/modules/crowdsec/engine.py`, `app/modules/crowdsec/watching.py`; change `config.py`, `.env.example`, `stack_names.py`, `scheduler.py`; test `tests/test_crowdsec_watching.py`.

**Interfaces:**
- `engine.stack(password, feed_key) -> str` (compose), `engine.CrowdSec(http, settings, password, feed_key)` with `feed(lines)`, `attacks_since(seconds) -> list[dict]`.
- `watching.tick()` once a minute, never two at a time; `watching.round(now, docker, crowdsec)`; `watching.stop()`.
- `AttackWatch`: one row: `wanted`, `running`, encrypted `password_enc` and `feed_key_enc`, `read_to`, `read_at`, `seen_at`, `problem`.

- [ ] Tests: the stack has no socket, no folder of the server, ports only on 127.0.0.1, the exact version; nothing happens until wanted; then it starts, and what was written before isn't sent; lines go in parts of 2,000 and the place moves only after each was taken; older than an hour is left out; when it doesn't answer the round ends quietly with a problem; unwanted or switched off for everybody, it stops and its data stays; no app can be called `tetra-crowdsec`.
- [ ] Fail, write, pass (also on PostgreSQL), commit.

### Task 3: Attacks by app and team

**Files:** create `app/modules/crowdsec/attacks.py`, `words.py`, `report.py`, `schemas.py`, `api.py`, `plugin.py`; `engine_apps.app_at(session, host)` shared with analytics; tests `tests/test_crowdsec_attacks.py`, `tests/test_crowdsec_api.py`.

**Interfaces:**
- `attacks.keep(session, alerts, now) -> int`, `attacks.forget_old(now) -> int`
- `GET /console/security/attacks/summary?period&project`, `GET /console/security/attacks?period&project&app&kind&search&page`, `GET /console/security/attacks/from/{address}`, `GET|PUT /admin/security`

- [ ] Tests: Review Focus 2, 4 and 5; an attack on no app is for platform admins only; a member gets the summary and 403 for the list; kinds have plain names and an unknown one a readable one; 90 days; 50,000 a day; start and stop are in the audit log; notices `security.attacks` (20 in an hour on one app, once a day) and `security.stopped` (after 15 minutes, once).
- [ ] Fail, write, pass; sort routes, writes and snapshots; commit.

### Task 4: What to put right, in all projects

**Files:** `app/modules/security/{api,checks,plugin}.py`; places `security_tabs`, `security_cards` in `app/plugins.py`, `core/api.py`; test in `tests/test_project_security.py`.

- [ ] `GET /console/security` gives for each project the checks that need fixing. Docker is asked once. Test, write, commit.

### Task 5: The console

**Files:** `src/contract/{security,attacks}.ts`, `src/plugins/security/security-page.tsx`, `src/plugins/crowdsec/*`, `src/sample/attacks.ts`, `src/sample/backend.ts`, registry, `open-screen.ts`, `panel-map.tsx`, `activity-words.ts`, `e2e/security.spec.ts`, `quality.spec.ts`.

- [ ] Overview (state, four numbers, graph, aimed at, what they tried, to put right), Attacks (search, period, app, kind, window of one address), card in a project's Security tab, column on Projects, Platform admin, Security with one switch. Members see no addresses. Says when nobody is watching. Tests, look at wide and phone, commit.

### Task 6: `tetra`, AI apps, documents, and a real engine in CI

- [ ] `tetra security [attacks|from|watch on|off]`; tools `security_overview`, `security_attacks` (read only); `docs/OPERATIONS.md`, `CLAUDE.md`, ADR `0036`; in `tests/test_real_docker.py` a real CrowdSec finds a scan on the right app with the visitor's address, and a forged header blames nobody else.
- [ ] Whole suites; one fresh reviewer; fix pass; commit.
