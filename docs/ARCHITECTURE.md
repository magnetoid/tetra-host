# Architecture

Tetra Host is a multi-tenant hosting control plane with a small FastAPI core, plugin-based HTML surfaces,
and a contract-first `/api/v1` layer shared by the Next.js console, `tetra` CLI, and MCP server.

## Core responsibilities

- App boot and middleware wiring (`app/main.py`)
- Settings and production safety validation (`app/config.py`)
- Database engine/session boot plus legacy schema upgrades (`app/db/session.py`)
- SQLAlchemy models (`app/models/`)
- Plugin registry and navigation metadata (`app/plugins.py`)
- Shared services, provider clients, and HTTP abstraction (`app/services/`)
- JSON API contracts and routes (`app/api/`)
- Templates, static files, and shared layout for the server-rendered panel

The core should stay boring and stable. Product capabilities live in modules and services.

## Plugin/module contract

A plugin is its manifest and the routers with its endpoints:

```python
plugin = Plugin(
    PluginMeta("uptime", "Uptime", "Checks your sites and alerts you when one is down"),
    router,
    project_router,
)
```

It is added to `INSTALLED` in `app/modules/installed.py`.

Module layout:

```text
app/modules/<module>/
├── __init__.py
├── plugin.py       # the manifest and the routers
├── api.py          # its /api/v1 endpoints
├── project_api.py  # what a project's page in the console shows of it (some)
├── schemas.py      # what the endpoints take and answer (some)
├── service.py      # what it does
└── routes.py       # pages of the old server-rendered panel (some)
```

`dns`, `infra`, `plans`, `sso` and `team` have no plugin of their own. Another module's plugin mounts their endpoints.

## Runtime surfaces

- Server-rendered panel: plugin-owned HTML routes for operational admin workflows
- JSON API: typed `/api/v1` endpoints consumed by the web console, CLI, and MCP server
- GraphQL: a smaller query layer for flexible reads
- Next.js console: the control panel people use, in `apps/console/`
- CLI / MCP: automation and AI-agent operability over the same backend contract

## Template/skin system

Template resolution order:

1. `TEMPLATE_SEARCH_PATH` from `.env` (colon-separated override paths)
2. `app/themes/<THEME>/templates`
3. `app/templates`

Default theme: `cloud-industry`.

This allows customer/brand skins without changing route code.

## Design rules

- Keep route handlers thin; business logic belongs in services.
- Do not call provider APIs directly from routes; go through `app/services/`.
- Keep every provider integration replaceable.
- Let plugins own their routes and UI; core only loads them.
- Preserve dashboard, CLI, and MCP parity over the same API contract.
