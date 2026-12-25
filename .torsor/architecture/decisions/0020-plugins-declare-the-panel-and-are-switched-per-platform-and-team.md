---
type: decision
status: accepted
tags:
- adr
links:
- 0007-platform-is-modular-and-plugin-based
- 0012-mcp-is-the-third-product-surface-writes-are-double-gated-allow-writes-confirm
- 0019-team-project-environment-service-hierarchy-domains-are-account-level
created: '2026-12-15T00:00:00'
updated: '2026-12-26T00:00:00'
rules:
- id: tetra-plugins-declare-the-panel
  description: A plugin's manifest (PluginMeta in app/plugins.py) is the only way to add to the new
    console, and every endpoint of a plugin is guarded with require_plugin(key). A new /api/v1 route
    is sorted into PLUGIN_ROUTES or CORE_ROUTES in tests/test_plugin_guards.py.
  severity: warn
---

# ADR 0020: Plugins declare the panel and are switched per platform and per team

## Context
Features were modules since ADR 0007, but nobody could switch one off: the console's menu was
hard-coded and all of `/api/v1` was always open. The owner set the direction on 2026-12-15: the panel is
organised around projects, and "completely modular and working with plugins". The roadmap planned one
level of switches for now (the installation), with plan and organisation levels later.

## Decision
1. **The manifest.** `PluginMeta` says what a plugin is (`key`, `label`, `requires`, `audience`) and what
   it adds to the panel's fixed places (`contributes`). `GET /api/v1/meta/capabilities` answers with what
   is on for the person asking, and the console (`apps/console`) draws exactly that.
2. **Two levels now, not one.** The platform decides which plugins exist, for every team. A team's owners
   and admins switch off what their team doesn't use. Teams needed their own switch from the start: a
   panel full of other people's features is what made the old one confusing.
3. **One service answers "is it on?"**, `app/services/plugin_state.py`. Off at any level, or needing a
   plugin that is off, means off. Plan limits (roadmap phase 6) go in there.
4. **No row means on.** `plugin_state` holds only what somebody switched, so nothing disappeared when
   this shipped and a new plugin appears by itself.
5. **The platform's rows have an empty team, `""`, not NULL.** In SQLite and Postgres two NULLs are never
   equal, so the unique constraint on `(tenant_id, plugin_key)` would let the same platform switch in twice. The
   column has no foreign key for the same reason.
6. **`PLUGINS_DISABLED`** in the server's settings wins over both. It is for emergencies, and the panel
   shows such a plugin as locked.
7. **Off means closed, not deleted.** Every endpoint, GraphQL field and old panel page of the plugin
   answers 404 with `plugin_disabled`. Its data stays, and what customers run goes on: sites, databases,
   mailboxes and their backups. Only work the plugin does itself pauses: cron jobs and uptime checks.
   AI keys already handed out keep working, and the question before switching off says so.
8. **Parity (ADR 0012).** `tetra plugins list|on|off`, with `--platform` for platform admins. MCP lists
   plugins but can't switch them.
9. **Domains, DNS and Mail are core** (owner, 2026-12-24). They were switchable plugins at first. The
   panel can't open an app without DNS, and mail belongs to a project's domains. They still declare a
   manifest; old rows and `PLUGINS_DISABLED` don't switch them off.

10. **Only platform admins see and switch plugins** (owner, 2026-12-26), which replaces the second half of
   point 2. Owners and admins of a team switched them at first. `/plugins`, `/plugins/{key}/settings` and the
   "Plugins" section need the platform admin role, and other people are told only that a page isn't available. The
   team level stays in `plugin_state`, for a platform admin's own team and for setting it per account later.

## Consequences
- A platform admin's own work (`admin_sections`, importers, prices) depends only on the platform's
  switches, so nobody locks themselves out with their team's.
- A new endpoint makes `tests/test_plugin_guards.py` fail until it is sorted to a plugin or the core.
- A new plugin needs its manifest, its folder in `apps/console/src/plugins/`, and
  `UPDATE_SNAPSHOTS=1 pytest tests/test_plugin_manifests.py`, which hands the manifests to the console's
  sample and tests.
- `/api/v1` is still one file. Splitting it per plugin (roadmap phase 1) is now a move without a change
  in behaviour.

## Not decided here
Plan limits, switches per project, plugins from outside developers, and installing code at runtime.
