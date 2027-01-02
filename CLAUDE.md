# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Tetra Host is a Cloud Industry branded, open-source multi-tenant hosting control panel that replaces
Coolify + Plesk. Apps and sites run on the native **Tetra Engine** (Docker/compose driven directly); it
also orchestrates **Mailcow** (mail), **Cloudflare** (DNS), **Hetzner Cloud** (own-infra compute
provisioning), plus a **GlitchTip** sidecar for errors; visitors are counted by the panel itself (ADR 0022) — behind a single admin/tenant surface.

**Direction (ADR 0017 + ADR 0018, `docs/architecture/roadmap.md`):** the Tetra Engine is the deploy
backend. **Coolify is an import source only** (rule `tetra-coolify-import-source-only`): the panel does
not list, deploy or configure Coolify apps; the only Coolify code is the importer
(`app/modules/importers/`, read-only client `coolify_source.py`). Features Coolify used to provide
(managed databases, volume management, exec, build settings) come back as engine features; restart,
cancel, a read-only volume listing and managed databases with backups are back already. Target tenancy is platform → reseller (hosting company) → customer → team member,
with plugins toggled at runtime. Check the roadmap phase before starting structural work.

The repo contains **two independent applications**:

- `app/` — the backend: Python **FastAPI**, and an older server-rendered panel (**Jinja2/HTMX**) at the panel's own address (systemd → `uvicorn app.main:app` on `127.0.0.1:8088`).
- `apps/console/` — the project-first console (**Next.js 16 / React 19**, port 3100), and the only one (ADR 0033): old addresses are redirected in `src/lib/moved.ts`. This Next.js has breaking changes vs. training data — read `node_modules/next/dist/docs/` before writing Next code. Platform admin (`/admin`: accounts, admins, plans, AI credits, audit log, plugins) is here too, from the manifests' `admin_sections`. Every screen comes from a plugin's manifest, so no file outside `src/plugins/` may import a plugin. It runs on sample data (`TETRA_SAMPLE_DATA=1 pnpm console:dev`) or against a real backend (`BACKEND_API_BASE_URL`, default this machine's port 8088). Its project endpoints are `/api/v1/console/*` in `app/modules/console/`; the sample in `src/sample/backend.ts` answers the same ones, so change both. Check with `pnpm console:check`, and both halves together in a browser with `pnpm --dir apps/console test:real`. See `apps/console/README.md`.

## Commands

Python backend (run from repo root; uses a `.venv`):

```bash
pytest                          # full suite (pytest.ini sets pythonpath=.)
pytest tests/test_auth.py       # single file
pytest tests/test_auth.py::test_login_flow   # single test
ruff check .                    # lint (line-length 100)
uvicorn app.main:app --reload --port 8088     # run locally
```

Console (from repo root, via root `package.json` proxy scripts, or inside `apps/console/`):

```bash
pnpm console:dev      # next dev
pnpm console:check    # lint + typecheck + vitest (run this before claiming console work is done)
pnpm console:test     # vitest run
```

Ops scripts: `scripts/deploy.sh` (roll a server forward: DB backup, pull, migrate, restart, slot swap of the console), `scripts/install.sh` (systemd install), `scripts/bootstrap-admin.sh` (seed admin),
`scripts/check-production.sh` (run before restarting prod — it gates `systemd/tetra-host.service`).

## Tetra CLI (`tetra_cli/`)

`tetra` is a Python CLI (argparse + httpx, no new deps) that mirrors the dashboard against the same
`/api/v1` contract — per the charter's dashboard↔CLI parity rule. Run it without installing via
`python -m tetra_cli ...` or `scripts/tetra ...`; `pip install -e .` exposes the `tetra` command.

- `tetra login --url https://panel.cloud-industry.com` signs this computer in for 90 days: it makes an API key named after the computer (Profile, API keys) and keeps it in `~/.config/tetra-host/config.json` (override with `TETRA_API_URL` / `TETRA_TOKEN` env). `tetra logout` ends the key.
- `tetra account show|update|photo|password` (a new email asks for your password), `tetra panel-mail show|set|test|log` (platform admins: the SMTP server the panel sends its own email through; `set --password` asks on the terminal, and none of it is in MCP), `tetra team activity [--project SLUG]`.
- `tetra deploys list|git|redeploy|settings|rollback|cancel` (git deploys stream build logs live), `tetra deploys key show|make|check|rm|accept-host REPOSITORY` (the deploy key of a private repository), `tetra github show|repositories|deploy OWNER/NAME|app PROJECT|disconnect ACCOUNT` (the team's connection with GitHub; connecting needs a browser), `tetra db list|create|connection|link|backup|backups|restore|schedule|rm`, `tetra backup list|now|restore|schedule|status|mail` (files and databases of apps, on the server and off it; `mail` is the whole mail server, for platform admins), `tetra deploys env list|set|rm|refs` (values may hold `${{service.field}}` references, ADR 0019; `list` says whether changes wait for a deployment), `tetra apps search [WORDS]`, `show APP` and `popular [today|top]` (the marketplace; platform admins `--hide OWNER/NAME`), `tetra apps catalog|install|start|stop|restart|logs` (`install APP --new-project NAME` makes a project for it; it shows the installation live, which goes on without it), `tetra apps volumes APP [add|move|detach|attach|delete]` (the folders an app from Git keeps through its deploys), `tetra analytics [app] [--by page|source|country|device|robot|failed] [--csv]` (without an app: all of them, by project; with one, Cloudflare's numbers for its domains too; `--by` also says what changed), `tetra usage [--period 24h|7d|30d] [--account SLUG]` (what apps really use, by project; and your plan), `tetra errors <app>`, `tetra dns zones|records|add|rm`, `tetra domains list|overview|add|check|verify|rm`, `tetra mail show|records|usage|domain|mailbox|alias|quarantine|backups|restore` (a password the panel makes is printed once), `tetra teams`, `tetra accounts list|show|new|owner-link|cancel-link` (platform admins: every account with its owners, a new one, a link for an owner, and ending one), `tetra tenants plan SLUG PLAN` (they put a team on another plan), `tetra project …` (`show SLUG` lists all its services, `map SLUG` what each uses, keeps and what failed, `service SLUG NAME` tells about one, `security SLUG` says what to put right, `mail SLUG` shows the project's mail, `dns SLUG` where its domains' DNS is kept, `storage SLUG` its buckets), `tetra plugins list|on|off|settings` (platform admins: their team's switches, or everybody's with `--platform`), `tetra import list|show|coolify|stage|cutover|rollback|finalize` (finalize removes the stopped Coolify containers, keeps their volumes and ends rollback), `tetra audit [--account WORDS]` (platform admins: who changed what), `tetra dashboard`.
- It's a thin client over [tetra_cli/client.py](tetra_cli/client.py) (injectable httpx transport → tested in-process with `httpx.MockTransport`). **When you add a dashboard feature, add the matching CLI command.** It goes in the file of its area in `tetra_cli/commands/`, whose `add_to` holds the options;
  `tetra_cli/panel.py` has what commands ask in the same way, `output.py` how they print.
- `tetra mcp serve` ([tetra_cli/mcp.py](tetra_cli/mcp.py), its tools by area in `tetra_cli/tools/`) exposes the **third parity surface**: a hand-rolled MCP (JSON-RPC over stdio, no new deps) wrapping the same `/api/v1` contract so an AI agent sees exactly what a human does. Writes are double-gated — `--allow-writes` at startup **and** `confirm=true` per call; billable/admin ops (Hetzner, plans, tenants) and DNS writes are not exposed at all (ADR 0012).
- `tetra mcp keys|connect|disconnect`: a person's AI apps, which use the same tools at the panel's own `/mcp` (`app/modules/mcp/`, ADR 0021) with a key each (`api_tokens.kind = mcp`) that works nowhere else, or a connection made by signing in at the console's `/connect` (ADR 0028; the same row plus `client_id`, its codes and tokens in `ai_app_codes` and `ai_app_tokens`). An argument of a tool that isn't free text goes into an address: `_FREE_TEXT` in `tetra_cli/mcp.py` names those that don't. `tetra team disconnect-ai` is an owner's way to cut off a member's.

## Backend architecture (`app/`)

**Plugin-based modules.** Each feature is a module under `app/modules/<name>/` with a `plugin.py`, registered
in order in [app/modules/installed.py](app/modules/installed.py) `INSTALLED` and mounted through the global
`registry` ([app/plugins.py](app/plugins.py)). A `plugin.py` is `plugin = Plugin(PluginMeta(...), router, ...)`; only one that has more to do at the start (`backups`) is a class of its own. Its `PluginMeta` is the **manifest** (ADR 0020): key, label, what it
`requires`, what it `pauses` when off, and what it adds to the panel (`contributes`: menu, project tabs, overview
cards and services (what a project has besides apps and databases), settings, the tabs, settings and cards of an
app's own page (`app_tabs`, `app_settings`, `app_cards`, ADR 0024), what services use (`use_cards`), where the code of a new app comes from and more in its Git settings (`git_sources`, `git_settings`), numbers on Projects (`project_numbers`: a column and up to two totals), a domain's tabs, "+ New"), and its own `settings`, which a platform admin sets for their team on
the plugin's page (`/settings/plugins/<key>`) and code reads with `plugin_settings()` from `app/services/plugin_settings.py`. **To add a feature, create a new module + plugin and add it to `INSTALLED`** —
don't bolt routes onto existing modules. `auth`, `public`, `dashboard`, `account`, `admin`, `oidc`, `workspaces`, `domains`
(with DNS) and `mail` belong to the core, which can't be switched off.

**Plugins are switched at runtime**, by platform admins only: for everyone, or for their own team.
[app/services/plugin_state.py](app/services/plugin_state.py) is the only place that answers whether a plugin is on;
`PLUGINS_DISABLED` wins over both levels. One with `starts_off` in its manifest is off until it is switched on for everyone (`previews`: screens of what is planned, for platform admins, without a backend). Every way in is guarded with `require_plugin(key)` from `app/api/deps.py`
(`level="platform"` for platform admins' work), and answers 404
`plugin_disabled` when off. **Sort every new `/api/v1` route in `tests/test_plugin_guards.py`** (it fails until you
do), and after changing a manifest run `UPDATE_SNAPSHOTS=1 pytest tests/test_plugin_manifests.py`, which writes the
manifests for `apps/console`. The whole of `/api/v1` is guarded by `tests/test_openapi_snapshot.py` — regenerate
with `UPDATE_SNAPSHOTS=1` only for intended changes. An endpoint's function name is part of that contract.

A module typically has: `api.py` (its `/api/v1` endpoints, thin handlers), `service.py` (business/provider logic),
`plugin.py`, and often `schemas.py` (what the endpoints take and answer). `project_api.py` is what a project's page in
the console shows of it, and `<what>_api.py` a part big enough for a file (`deploys/volumes_api.py`). `routes.py` is only
for the old server-rendered pages (and `oidc`). In `deploys/`, `service.py` is what can be asked for, `work.py` what then
happens in the background and `taking_over.py` how a new version replaces the one that runs; `console/app_page.py` is the
page of one app and `console/state.py` the only place that says how a service is (its state and its problems, for every screen, the CLI and AI apps). What several modules' answers share is `app/api/answers.py`; the current
time and times with a zone are `app/times.py`. The keys of some plugins aren't their folder's name: `jobs` is `cron`,
`apps` is `templates` (the marketplace: which templates are one app is `app/catalog/shelf.json`, read by `app/services/shelf.py`; what is popular on GitHub is counted once a day by `app/modules/apps/popular.py`, and `app/catalog/popular.json` says what is left out), `billing` is `usage`, and `reseller` holds `storage`, `ai` and `addons`. `dns`, `infra`, `plans`,
`sso` and `team` have no plugin of their own; another module's mounts their endpoints. An app's own domains are routes beside it: `app/modules/domains/state.py` says whether one
really opens its app (see "The router and own domains" in `docs/OPERATIONS.md`). `platform_accounts` (every account, for platform admins, ADR 0026), `panel_mail` (the panel's own email, ADR 0030: nothing sends directly, code queues with `Outbox(session).tell` from `app/services/outbox.py` and a text from `app/services/mail_texts.py`; links need `CONSOLE_URL`), `console` (the new console's
project endpoints), `deploys`, `sso` and `team` are part of the core. Backups of apps and of the panel are `app/modules/backups/` (restic in a container, see "Backups" in `docs/OPERATIONS.md`); one runs at a time (`ones_turn`), `mail.py` is what a mail server is made of and `mailboxes.py` brings one mailbox back (ADR 0027), and a plugin that keeps something about apps hears of their removal through `app/services/removals.py`. Requests and visitors are counted in `app/modules/analytics/counting.py` from the router's log (`LOG_LABELS` in `app/services/edge.py` make it write one), which the scheduler reads once a minute; no address of a visitor is stored. `reading.py` is what a line says (country and robot from `open_data/`, nothing over the network), `summing.py` adds up finished days at night, for a year (ADR 0034), and `report.py` is the one report for the console, its CSV, `tetra analytics --by` and AI apps. What apps really use is measured in `app/modules/billing/measuring.py`, beside the scheduler (`usage_hours`, `usage_days`), and read by `measured.py`; `None` there is unknown, never 0. An answer that takes long to work out and is read again and again goes through `kept_when_slow` (`app/services/slow_answers.py`), with the team in its key. Analytics and errors resolve an engine app through
`app/services/engine_apps.py` (`resolve_engine_app`).

**Keep the core clean and simple** (rule `tetra-clean-simple-core`, ADR 0007): `app/main.py` is wiring only,
cross-cutting logic lives in `app/services/`, and every capability arrives as a plugin/module — never grow the
core to fit a feature. Recent additions follow this: the **reseller marketplace** (`app/modules/reseller/`)
resells Cloudflare plans/services (`service.py`) and OpenRouter AI models (`ai_service.py`) to
tenants behind thin provider clients (`app/services/{cloudflare,openrouter}.py`), scoped via `TenantResource`;
plus the **account** self-service and **audit-log** surfaces on `/api/v1` + `tetra` CLI.

**Layering (enforce this).** Route handlers stay thin; all provider and domain logic lives in service
classes (`app/modules/*/service.py` and `app/services/`). Provider clients —
`app/services/{mailcow,cloudflare,hetzner,glitchtip}.py`, plus supporting services
(`builder`, `registry`, `docker_engine`, `edge`, `github_webhook`, `secrets`, `quota`, `limits`) —
go through the shared retrying HTTP helper
[app/services/http.py](app/services/http.py) (`request_json`, raises `ProviderAPIError`). A service that won't do
something raises a `Refused` (`app/services/refusals.py`) with a message for people and a status. `app/api/errors.py`
turns that, engine errors and provider errors into answers, so an endpoint catches only what it answers differently.

**Three entry surfaces share the same services:**
- Server-rendered HTML/HTMX routes (the `app/modules/*` routers) — session-cookie auth, `require_admin`.
- A JSON contract API at `/api/v1` (each module's `api.py`, with its Pydantic models in `schemas.py`; who is asking in `app/api/deps.py`, tokens in `app/api/security.py`) — this is what the console, the `tetra` CLI, and the MCP server all consume.
- The MCP server (`tetra mcp serve`, and `/mcp` for people's own AI apps) — a thin AI-agent surface over the same `/api/v1` contract (see Tetra CLI above). Dashboard ↔ CLI ↔ MCP parity is a charter rule.

**App wiring** is in [app/main.py](app/main.py) `create_app()`: middleware (signed `SessionMiddleware`,
gzip, security headers, optional `TrustedHost`/HTTPS-redirect), plugin loading, and a `inject_core_context`
middleware that populates `request.state` (current admin, current tenant, `csrf_token`) for every request.
Health/readiness: `/health`, `/ready`.

**Config** is centralized in [app/config.py](app/config.py) (`Settings`, pydantic-settings, cached via
`get_settings()`). All env vars are documented in `.env.example`. Notable: `DATABASE_URL` is auto-normalized
to async drivers (`sqlite+aiosqlite` / `postgresql+asyncpg`); production refuses to boot with a default
`APP_SECRET`; provider write-actions are gated behind `ENABLE_PROVIDER_ACTIONS=false`.

**Persistence.** Async SQLAlchemy 2.0. Engine/session in [app/db/session.py](app/db/session.py) — use
`session: AsyncSession = DB_SESSION` in routes (it saves before the answer goes out; a bare `Depends(get_db_session)` saves after), or `session_scope()` for background/lifespan work. Models in
`app/models/` (tenancy: `AdminUser`, `Tenant`, `TenantResource`, `TenantInvite`, `ApiToken`, `Plan`; engine:
`Deployment`, `Domain`, `AppEnvVar`, `DeployHook`, `DeployKey` (how a team reads a private repository, ADR 0031), `GitHubAppSetup`, `GitHubConnection`, `GitHubRepository` and `GitHubLink` (the plugin GitHub, ADR 0037: what a team proved it administers, and which app uses it), `AppVolume` (a folder that an app from Git keeps, ADR 0032), `PreviewEnv`; plus billing, jobs, uptime, notifications,
SSO and `AuditEvent`, whose `through` names the AI app that acted; hierarchy: `WorkspaceProject`, `Environment`, `WorkspaceApp`, `MapPlace` (where a card of the project's map is, ADR 0025) — team → project →
environment → service (ADR 0019), where `apps` indexes engine stacks as services of a `kind` (`app`: deploys,
installs, imports, previews; `database`: managed databases) and is kept current by
`app/modules/workspaces/service.py` `sync()`; git deploy, template install and database create take an optional
`environment_id` and record the service there at once via `app/services/placement.py`, and stack names are
unique across tenants (`app/services/stack_names.py`), also after an app is removed while its volumes stay
(`app/services/kept_data.py`), and Docker is asked before a name is given, outside a transaction
(`placement.ensure_nothing_there`)), re-exported from `app/models/__init__.py`. **A schema change is an Alembic migration** (`alembic/versions/`, see `docs/OPERATIONS.md`). On PostgreSQL nothing else
makes tables: an empty database starts from `app/db/tables_at_0033.py` (never edited), and `init_db()` refuses one that
isn't up to date (`app/db/versions.py`). On SQLite `init_db()` also makes the tables of a new file and mends old ones
(`app/db/old_sqlite.py`: add nothing there). The rows of every start are in `app/db/first_rows.py`. Two requests can write
at once on PostgreSQL: what must happen once needs a constraint, a condition in the `UPDATE` or `QuotaService.wait_turn()`,
and a test with `tests/two.py`. Production currently runs SQLite at `/opt/tetra-host/data/tetra_host.db`.

**Multi-tenancy is a hard requirement, not a feature flag.** Data access, API responses, and admin behavior
must isolate by tenant. The codebase is mid-migration from platform-global to tenant-aware — see
`app/services/tenants.py`, `app/services/tenant_resources.py`, and the `current_tenant_*` fields on
`request.state`. Treat any remaining platform-global shortcut as debt.

**Every change leaves an audit event**: `record()` from `app/services/audit.py`, in the same transaction, with `account=` when a platform admin works in another account. It never holds a secret. Sort a new write in `tests/test_audit_complete.py`, and give its action a sentence in `apps/console/src/plugins/core/activity-words.ts` (a test fails until you do both).

**Auth & CSRF.** Session-cookie admin auth ([app/modules/auth/service.py](app/modules/auth/service.py),
`ensure_bootstrap_admin` seeds from `ADMIN_BOOTSTRAP_*`). Protect routes with `require_admin` from
`app.routes`. **All state-changing form POSTs must validate CSRF** via `verify_csrf_token`
(`app/routes/deps.py`); the token is rendered into forms and read back from the session.

## Tests

`pytest` against FastAPI `TestClient` (`tests/conftest.py`). The suite runs on SQLite, or on PostgreSQL with
`DATABASE_URL=postgresql://USER@HOST/test_NAME pytest` (CI does both; `tests/databases.py`; markers `needs_postgres` and
`needs_sqlite`). The fixture spins up a throwaway DB (on SQLite `data/test_tetra_host.db`, made anew for each test) and sets test env vars before importing the app, so
tests run with no external providers. `extract_csrf_token(html)` helper exists for exercising CSRF-protected
form flows.

## Conventions

- Keep handlers thin; put logic in services. Add/extend a module + plugin rather than fattening `main.py`.
- Typed boundaries: Pydantic contracts for the JSON API, explicit service method signatures.
- When adding provider calls, route them through `app/services/http.py` and let `ProviderAPIError` through.
- `.torsor/` markdown is project memory/architectural intent (the `torsor-helper` MCP server reads it); keep it accurate when architecture changes. `AGENTS.md` is generated from it.
