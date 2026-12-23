# MCP per user, step 1: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. The owner chose to have it built in this session, with one fresh review at the end.

**Goal:** each person connects their own AI app to `{BASE_URL}/mcp` with a key made only for that app, and it can do no more than they can.

**Architecture:** `POST /mcp` checks the key, then runs the present `MCPServer` (`tetra_cli/mcp.py`) with a `TetraClient` whose transport calls the app itself, in the same process. Each inner call carries the key's id in the ASGI scope, which nobody can set from outside, and `get_current_api_admin` checks key, person and team again. So tools, roles, plugins and limits stay in one place.

**Spec:** `docs/superpowers/specs/2026-12-23-mcp-per-user-design.md`

## Global constraints

- No new dependencies. No provider calls in tests. Line length 100. New columns only by Alembic.
- Interface text: plain words, sentence case, no em dashes, "team" and never "tenant".
- Outside `src/plugins` nothing in the console imports a plugin, and a plugin imports no other. The sample backend answers as the real one does.
- A key's secret is answered once and never logged. Only its SHA-256 is stored.
- Writes need both the key's permission and `confirm=true` (ADR 0012).

## Decisions

- **Protocol:** 2025-11-25, 2025-06-18 and 2025-03-26, answered as plain JSON without sessions. A client of 2026-07-28 gets a 400 that isn't one of the new error codes, and by the specification falls back to `initialize`. The new revision itself can follow in step 2.
- **`api_tokens.kind`** (`api` or `mcp`) instead of a new table: a key works only where its kind belongs.
- **`audit_events.through`** is filled from a context variable, so every present and future writer of an event gets it, work that goes on in the background included.
- **Threads:** the tools are synchronous, so they run in threads of their own limit. Sharing the default ones could block: the inner calls need them too.
- **The outer check closes its session before the tool runs.** SQLite allows one writer at a time.
- **Counts of AI apps are part of `/team`** (core), as the design puts them in Members.
- **Migration number:** 0017 here and also on the `backups` branch. Whichever lands second is renumbered.

## Tasks

### 1. Arguments can't change the address
`tetra_cli/mcp.py`, `tests/test_mcp.py`. An argument that goes into a path must match `[A-Za-z0-9@][\w.@:+-]*`. Test over **every** tool: with `x/connection?y=` and `..` in each text argument, no request goes to a path that the tool doesn't have with harmless values. Also: arguments that aren't an object are a tool error, `initialize` answers only a version it knows, read tools carry `readOnlyHint`.

### 2. Keys that only open MCP
`0017_ai_app_keys.py` (`api_tokens.kind`, `audit_events.through`), `ApiTokenService(kind=…)`, `app/modules/mcp/{plugin,routes,service}.py`, manifest `mcp` / "AI apps" with `account_sections` item `mcp.ai-apps`.
- `GET /console/ai-apps` → `{address, keys: [{id, name, changes, prefix, createdAt, lastUsedAt, expiresAt}]}`
- `POST /console/ai-apps {name, changes, days}` → 201, the key and `secret`. `days` is 30, 90 or 365. A name in use → 409.
- `DELETE /console/ai-apps/{id}` → own keys only, else 404.
Tests: an MCP key gets 401 on `/api/v1`, isn't listed among API keys and can't be revoked there; the other way round too.

### 3. The address
`POST /mcp` in the module. Tests: no key, wrong, expired, revoked, API key → the same 401; a person switched off; a person in another team; plugin off; another website's Origin → 403; notification → 202; GET → 405; broken JSON → 400; unknown version header → 400; limit per minute → 429; "only look" hides and refuses changing tools; `confirm` needed; a member is refused what members may not do; two teams never see each other's data; many calls at once don't block.

### 4. Activity
`through` in `EventOut`, `AuditEventSummary` and the CSV. A change made through MCP carries the key's name, one made in the panel doesn't.

### 5. Members and the CLI
`TeamMemberSummary.ai_apps` (only for owners and platform admins), `DELETE /team/members/{id}/ai-apps`. `tetra mcp keys|connect|disconnect`.

### 6. The page
`apps/console/src/plugins/mcp/`, contract, sample backend, "through" in Activity and the audit log, Members. Unit tests, one browser test, the quality list, `test:real`.

### 7. Checks, documents, review
All suites, a look in a browser, a real MCP client over HTTP. ADR 0021, `CLAUDE.md`, `docs/OPERATIONS.md`, console docs. One fresh reviewer, then one round of fixes.

## Review focus

1. Text in an argument that reaches another address, such as a database's password.
2. A header or body from outside that makes an inner call count as somebody else.
3. A person removed or moved to another team while their AI app is connected.
4. Many calls at once: blocked threads, "database is locked".
5. A changing tool reached with an "only look" key by any route.
