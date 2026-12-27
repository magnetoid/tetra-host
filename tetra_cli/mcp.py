"""Tetra MCP server — the platform's third surface (dashboard ↔ CLI ↔ MCP parity).

Implements the Model Context Protocol's stdio transport by hand — JSON-RPC 2.0,
one message per line — so the CLI keeps its no-new-dependencies rule. Every tool
is a thin, typed wrapper over the same ``/api/v1`` contract the dashboard and CLI
use (via :class:`TetraClient`), so an AI agent sees exactly what a human sees.

Safety model (writes are human-gated):
- Read tools are always listed and callable.
- Write tools exist only when the operator starts the server with
  ``tetra mcp serve --allow-writes``, and every write call must ALSO pass
  ``confirm=true`` — two explicit human decisions before anything changes.
- Billable/platform-admin operations (Hetzner provisioning, plans, tenants) and
  DNS writes are deliberately NOT exposed at all.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any, TextIO
from urllib.parse import urlsplit

import httpx

from tetra_cli.client import TetraClient, TetraError

PROTOCOL_VERSION = "2025-11-25"
PROTOCOL_VERSIONS = (PROTOCOL_VERSION, "2025-06-18", "2025-03-26")
_SERVER_INFO = {"name": "tetra-mcp", "version": "1.0.0"}

_CONFIRM = {
    "confirm": {
        "type": "boolean",
        "description": "Must be true. Ask the human operator before setting it.",
    }
}


def _schema(properties: dict[str, dict] | None = None, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": properties or {}, "required": required or []}


def _project_arg(description: str) -> dict[str, dict]:
    return {"project": {"type": "string", "description": description}}


def _without_addresses(channels: list[dict]) -> list[dict]:
    """Whoever knows a webhook's whole address can write to its channel."""
    return [
        {**{k: v for k, v in channel.items() if k != "url"},
         "host": urlsplit(channel.get("url") or "").hostname}
        for channel in channels
    ]


def _without_logs(deployments: list[dict]) -> list[dict]:
    """Build logs are long. ``get_deployment`` has the one that is asked for."""
    return [{k: v for k, v in row.items() if k not in {"log", "steps"}} for row in deployments]


def _set_env_var(client: TetraClient, a: dict) -> dict:
    # The panel answers with all of the app's variables, also those nobody marked as secret.
    client.deploy_env_set(
        a["project"], a["key"], a["value"], is_secret=bool(a.get("is_secret", False))
    )
    return {"project": a["project"], "key": a["key"], "saved": True, "applies": "on the next deploy"}


_TOOLS: list[dict[str, Any]] = [
    # ── Reads (always available) ───────────────────────────────────────────
    {
        "name": "list_apps",
        "description": "List the tenant's deployed apps (native Tetra Engine inventory) with status and domain.",
        "inputSchema": _schema(),
        "write": False,
        "handler": lambda c, a: c.apps(),
    },
    {
        "name": "list_deployments",
        "description": "Recent native deployments (builds) with status, ref, image and domain. "
                       "get_deployment has the build log of one.",
        "inputSchema": _schema(),
        "write": False,
        "handler": lambda c, a: _without_logs(c.native_deploys()),
    },
    {
        "name": "get_deployment",
        "description": "One deployment's full status + build log — use it to explain why a build failed.",
        "inputSchema": _schema(
            {"deployment_id": {"type": "string", "description": "Deployment id"}},
            ["deployment_id"],
        ),
        "write": False,
        "handler": lambda c, a: c.deploy_status(a["deployment_id"]),
    },
    {
        "name": "explain_deployment",
        "description": "Diagnose a deployment's build/run outcome and get suggested fixes "
                       "(heuristic analysis, AI-enriched when configured) — use this to explain a failed build.",
        "inputSchema": _schema(
            {"deployment_id": {"type": "string", "description": "Deployment id"}},
            ["deployment_id"],
        ),
        "write": False,
        "handler": lambda c, a: c.explain_deployment(a["deployment_id"]),
    },
    {
        "name": "explain_error",
        "description": "Diagnose a captured runtime error (from the Errors tab) and get suggested "
                       "fixes (heuristic analysis, AI-enriched when configured). Needs the engine "
                       "app name and the GlitchTip issue id.",
        "inputSchema": _schema(
            {
                "project": {"type": "string", "description": "Engine app (compose project) name"},
                "issue_id": {"type": "string", "description": "GlitchTip issue id"},
            },
            ["project", "issue_id"],
        ),
        "write": False,
        "handler": lambda c, a: c.explain_error(a["project"], a["issue_id"]),
    },
    # Workspace hierarchy (team → project → environment → app). Read-only by design:
    # creating, moving and deleting stays with the dashboard and CLI (ADR 0012), and the
    # platform-wide app list is an admin surface, so it is not exposed either.
    {
        "name": "list_teams",
        "description": "Teams the caller can see (their own; platform admins see all).",
        "inputSchema": _schema(),
        "write": False,
        "handler": lambda c, a: c.teams(),
    },
    {
        "name": "get_team",
        "description": "One team with counts of projects, environments, apps and members.",
        "inputSchema": _schema({"team": {"type": "string", "description": "Team slug or id"}}, ["team"]),
        "write": False,
        "handler": lambda c, a: c.team_detail(a["team"]),
    },
    {
        "name": "list_team_projects",
        "description": "A team's projects with environment and app counts.",
        "inputSchema": _schema({"team": {"type": "string", "description": "Team slug or id"}}, ["team"]),
        "write": False,
        "handler": lambda c, a: c.team_projects(a["team"]),
    },
    {
        "name": "list_environments",
        "description": "A project's environments (production, staging, preview) with app counts.",
        "inputSchema": _schema(
            {
                "team": {"type": "string", "description": "Team slug or id"},
                "project": {"type": "string", "description": "Project slug or id"},
            },
            ["team", "project"],
        ),
        "write": False,
        "handler": lambda c, a: c.environments(a["team"], a["project"]),
    },
    {
        "name": "list_team_apps",
        "description": "A team's services (kind app or database) with their project, "
                       "environment and domain; optionally narrowed to a project/environment.",
        "inputSchema": _schema(
            {
                "team": {"type": "string", "description": "Team slug or id"},
                "project": {"type": "string", "description": "Project slug (optional)"},
                "environment": {"type": "string", "description": "Environment slug (needs project)"},
            },
            ["team"],
        ),
        "write": False,
        "handler": lambda c, a: c.team_apps(a["team"], a.get("project"), a.get("environment")),
    },
    {
        "name": "list_api_tokens",
        "description": "List the caller's personal API tokens (metadata only — no secrets). "
                       "Creating/revoking tokens is deliberately human-only (secret reveal + "
                       "account security), so those are not exposed here.",
        "inputSchema": _schema(),
        "write": False,
        "handler": lambda c, a: c.list_tokens(),
    },
    {
        "name": "two_factor_status",
        "description": "Whether the caller's account has TOTP two-factor auth enabled (and how "
                       "many backup codes remain). Enabling/disabling 2FA is deliberately "
                       "human-only (authenticator enrollment + password re-verification).",
        "inputSchema": _schema(),
        "write": False,
        "handler": lambda c, a: c.two_factor_status(),
    },
    {
        "name": "list_notification_channels",
        "description": "List the tenant's outbound webhook notification channels (name, host, "
                       "subscribed events, last delivery status — no secrets). Creating/deleting "
                       "and test-sends are human-only.",
        "inputSchema": _schema(),
        "write": False,
        "handler": lambda c, a: _without_addresses(c.list_notifications()),
    },
    {
        "name": "list_uptime_monitors",
        "description": "List the tenant's HTTP uptime monitors with their latest status "
                       "(up/down/unknown), latency, and last-checked time. Creating/deleting "
                       "monitors and on-demand checks are human-only.",
        "inputSchema": _schema(),
        "write": False,
        "handler": lambda c, a: c.list_monitors(),
    },
    {
        "name": "list_plugins",
        "description": "For platform admins: their team's plugins and whether each is on. The tools of "
                       "a plugin that is off answer 404 with the reason. Switching plugins is done by a "
                       "person, in the dashboard or the CLI.",
        "inputSchema": _schema(),
        "write": False,
        "handler": lambda c, a: c.plugins(),
    },
    {
        "name": "plugin_settings",
        "description": "For platform admins: what their team set for one plugin, by the setting's key. "
                       "`list_plugins` says what each setting is. Changing them is done by a person.",
        "inputSchema": _schema({"plugin": {"type": "string", "description": "The plugin's key"}}, ["plugin"]),
        "write": False,
        "handler": lambda c, a: c.plugin_settings(a["plugin"]),
    },
    {
        "name": "app_logs",
        "description": "Runtime container logs for an app.",
        "inputSchema": _schema(
            {
                **_project_arg("App/project name"),
                "lines": {"type": "integer", "minimum": 1, "maximum": 5000,
                          "description": "How many of the newest lines of each container (default 200)"},
                "period": {"type": "string", "enum": ["15m", "1h", "24h"], "description": "Leave out what is older"},
                "times": {"type": "boolean", "description": "Show when each line was written"},
            },
            ["project"],
        ),
        "write": False,
        "handler": lambda c, a: c.apps_logs(
            a["project"], lines=a.get("lines"), period=a.get("period"), times=bool(a.get("times"))
        ),
    },
    {
        "name": "app_compute",
        "description": "Live CPU/memory/network samples for an app's containers.",
        "inputSchema": _schema(_project_arg("App/project name"), ["project"]),
        "write": False,
        "handler": lambda c, a: c.apps_compute(a["project"]),
    },
    {
        "name": "app_volumes",
        "description": "An app's volumes and mounts, and the folders that an app from Git keeps through "
        "its deploys, with whether the running version has each one.",
        "inputSchema": _schema(_project_arg("App/project name"), ["project"]),
        "write": False,
        "handler": lambda c, a: c.apps_volumes(a["project"]),
    },
    {
        "name": "list_databases",
        "description": "Managed databases: name, engine, status, host:port on the team network "
        "and backup schedule. Passwords are never returned here.",
        "inputSchema": _schema({}),
        "write": False,
        "handler": lambda c, a: c.databases(),
    },
    {
        "name": "database_backups",
        "description": "A database's backups (newest first) with status, size and last restore.",
        "inputSchema": _schema(
            {"database_id": {"type": "string", "description": "Database id from list_databases"}},
            ["database_id"],
        ),
        "write": False,
        "handler": lambda c, a: c.db_backups(a["database_id"]),
    },
    {
        "name": "list_backups",
        "description": "The backups of an environment's apps: what each app has (files, databases), "
        "its last backup on the server and off it, and the schedule. Restoring is for people.",
        "inputSchema": _schema(
            {"environment_id": {"type": "string", "description": "Environment id from list_environments"}},
            ["environment_id"],
        ),
        "write": False,
        "handler": lambda c, a: c.backups(a["environment_id"]),
    },
    {
        "name": "list_previews",
        "description": "Per-branch preview environments (their branch, stack and URL).",
        "inputSchema": _schema(_project_arg("Optional app/project filter")),
        "write": False,
        "handler": lambda c, a: c.previews(project=a.get("project")),
    },
    {
        "name": "list_domains",
        "description": (
            "Custom domains with the DNS records to set, whether each opens its app "
            "(state: waiting, connecting or live) and what is missing (reason)."
        ),
        "inputSchema": _schema(_project_arg("Optional app/project filter")),
        "write": False,
        "handler": lambda c, a: c.domains(project=a.get("project")),
    },
    {
        "name": "project_mail",
        "description": (
            "A project's mail domains with their mailbox and alias counts, the account's mail domains "
            "that belong to no project, and domains of the project's apps where mail can be set up."
        ),
        "inputSchema": _schema(
            {"project": {"type": "string", "description": "The project's slug"}}, required=["project"]
        ),
        "write": False,
        "handler": lambda c, a: c.project_mail(a["project"]),
    },
    {
        "name": "dns_records",
        "description": (
            "The account's DNS zones, and the records of one of them, each with what it is for and the "
            "page of the console that manages it. Without a zone id: those of the first zone."
        ),
        "inputSchema": _schema(
            {"zone": {"type": "string", "description": "The zone's id, as this tool lists them"}}
        ),
        "write": False,
        "handler": lambda c, a: c.dns(a.get("zone")),
    },
    {
        "name": "project_dns",
        "description": (
            "A project's domains, where the DNS of each is kept, and for one of them the name servers "
            "to set and those the internet has now. Its records are in dns_records, each with what it is for."
        ),
        "inputSchema": _schema(
            {
                "project": {"type": "string", "description": "The project's slug"},
                "domain": {"type": "string", "description": "Which of its domains to tell more about"},
            },
            required=["project"],
        ),
        "write": False,
        "handler": lambda c, a: c.project_dns(a["project"], a.get("domain")),
    },
    {
        "name": "project_storage",
        "description": "A project's file storage buckets, and the account's buckets that belong to no project.",
        "inputSchema": _schema(
            {"project": {"type": "string", "description": "The project's slug"}}, required=["project"]
        ),
        "write": False,
        "handler": lambda c, a: c.project_storage(a["project"]),
    },
    {
        "name": "get_project_service",
        "description": (
            "How one app of a project is doing: what is live of it and since when, whether a new "
            "version is on its way, its address and the parts it is made of. Changes nothing."
        ),
        "inputSchema": _schema(
            {
                "project": {"type": "string", "description": "The project's slug"},
                "app": {"type": "string", "description": "The app's name"},
                "environment": {"type": "string", "description": "Environment slug (default: production)"},
            },
            required=["project", "app"],
        ),
        "write": False,
        "handler": lambda c, a: c.console_app(a["project"], a["app"], a.get("environment") or "production"),
    },
    {
        "name": "project_map",
        "description": (
            "A project as a map: each app and database with its state, what failed in its newest deployment, "
            "the names of its data, and which app uses which database through which variables (names only, "
            "never values). Changes nothing."
        ),
        "inputSchema": _schema(
            {
                "project": {"type": "string", "description": "The project's slug"},
                "environment": {"type": "string", "description": "Environment slug (default: production)"},
            },
            required=["project"],
        ),
        "write": False,
        "handler": lambda c, a: c.project_map(a["project"], a.get("environment") or "production"),
    },
    {
        "name": "project_security",
        "description": (
            "What to put right in a project so that nobody gets in who shouldn't, the worst first: "
            "apps that reach the server or other apps, passwords saved as plain variables (named, "
            "never shown), people without a second sign-in step. Changes nothing."
        ),
        "inputSchema": _schema(
            {"project": {"type": "string", "description": "The project's slug"}}, required=["project"]
        ),
        "write": False,
        "handler": lambda c, a: c.project_security(a["project"]),
    },
    {
        "name": "domains_overview",
        "description": (
            "Every domain the account owns, joined by apex: its DNS zone, mail domains and "
            "the hostnames routed to services (with project/environment)."
        ),
        "inputSchema": _schema(),
        "write": False,
        "handler": lambda c, a: c.domains_overview(),
    },
    {
        "name": "analytics",
        "description": "Requests, visitors and page views of all apps in production, by project. With an app's "
                       "name: that app's visits, top pages and where its visitors came from.",
        "inputSchema": _schema({
            "project": {"type": "string", "description": "App name. Leave out for all apps"},
            "period": {"type": "string", "enum": ["24h", "7d", "30d", "90d"], "description": "7d when left out"},
        }),
        "write": False,
        "handler": lambda c, a: (
            c.app_analytics(a["project"], period=a.get("period") or "7d") if a.get("project")
            else c.analytics(period=a.get("period") or "7d")
        ),
    },
    {
        "name": "analytics_at_cloudflare",
        "description": "What Cloudflare counted for an app's own domains: requests, how many it answered "
                       "by itself, visitors a day and threats.",
        "inputSchema": _schema({
            "project": {"type": "string", "description": "App name"},
            "period": {"type": "string", "enum": ["24h", "7d", "30d", "90d"], "description": "7d when left out"},
        }, ["project"]),
        "write": False,
        "handler": lambda c, a: c.app_at_cloudflare(a["project"], period=a.get("period") or "7d"),
    },
    {
        "name": "usage",
        "description": "What the plan allows, and how much of it is given to apps. For real use, see measured_usage.",
        "inputSchema": _schema(),
        "write": False,
        "handler": lambda c, a: c.usage(),
    },
    {
        "name": "measured_usage",
        "description": "What the apps and databases really used, by project: memory and disk in bytes, processor in "
                       "thousandths of one, traffic in bytes, AI in millionths of a dollar. null is unknown, not 0.",
        "inputSchema": _schema({
            "period": {"type": "string", "enum": ["24h", "7d", "30d"], "description": "7d when left out"},
        }),
        "write": False,
        "handler": lambda c, a: c.measured_usage(period=a.get("period") or "7d"),
    },
    # ── Writes (need --allow-writes AND confirm=true) ──────────────────────
    {
        "name": "deploy_git",
        "description": "Build a git repository and deploy it as a new app (async; returns the deployment id).",
        "inputSchema": _schema(
            {
                "git_url": {"type": "string", "description": "Repository URL"},
                "name": {"type": "string", "description": "App name"},
                "ref": {"type": "string", "description": "Branch (default main)"},
                "port": {"type": "integer", "description": "App port (default 3000)"},
                "environment_id": {
                    "type": "string",
                    "description": "Optional; create it in this environment "
                                   "(id from list_environments)",
                },
                **_CONFIRM,
            },
            ["git_url", "name", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.deploy_git(
            a["git_url"], a["name"], ref=a.get("ref", "main"), port=int(a.get("port", 3000)),
            environment_id=a.get("environment_id"),
        ),
    },
    {
        "name": "redeploy_app",
        "description": "Build an app from Git again and put it live (async; returns the deployment id).",
        "inputSchema": _schema(
            {"project": {"type": "string", "description": "App stack name"},
             "commit": {"type": "string",
                        "description": "Optional; an earlier deployed commit (default: newest of its branch)"},
             **_CONFIRM},
            ["project", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.redeploy(a["project"], commit=a.get("commit", "")),
    },
    {
        "name": "check_repository",
        "description": (
            "Whether the team's deploys can read a Git repository now, and the public half of its deploy "
            "key if it has one. A private repository needs that key added at the Git host by a person."
        ),
        "inputSchema": _schema(
            {"repository": {"type": "string", "description": "Its address, such as github.com/acme/shop"}},
            ["repository"],
        ),
        "write": False,
        "handler": lambda c, a: c.check_repository(a["repository"]),
    },
    {
        "name": "add_app_volume",
        "description": (
            "Keep a folder of an app from Git through its deploys. Files that are in it now come along "
            "at the next deploy, which stops the app while they are copied."
        ),
        "inputSchema": _schema(
            {**_project_arg("App/project name"),
             "name": {"type": "string", "description": "At most 30 of a-z, 0-9 and dashes, such as uploads"},
             "path": {"type": "string", "description": "The folder in the app, such as /app/uploads"},
             **_CONFIRM},
            ["project", "name", "path", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.app_volume_add(a["project"], a["name"], a["path"]),
    },
    {
        "name": "make_deploy_key",
        "description": (
            "Make a new deploy key for a private repository and return its public half, which a person "
            "adds at the Git host (read-only). A key in use works until a check passes with the new one."
        ),
        "inputSchema": _schema(
            {"repository": {"type": "string", "description": "Its address, such as github.com/acme/shop"},
             **_CONFIRM},
            ["repository", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.make_repository_key(a["repository"]),
    },
    {
        "name": "rollback_deployment",
        "description": "Instant rollback: redeploy a prior successful deployment's image (no rebuild).",
        "inputSchema": _schema(
            {"deployment_id": {"type": "string", "description": "The deployment to roll back to"},
             **_CONFIRM},
            ["deployment_id", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.rollback_deploy(a["deployment_id"]),
    },
    {
        "name": "cancel_deployment",
        "description": "Cancel a queued or building deploy; the app keeps its current version.",
        "inputSchema": _schema(
            {"deployment_id": {"type": "string", "description": "The deployment to cancel"},
             **_CONFIRM},
            ["deployment_id", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.cancel_deploy(a["deployment_id"]),
    },
    {
        "name": "restart_app",
        "description": "Restart an app's containers (same version, no rebuild).",
        "inputSchema": _schema({**_project_arg("App/project name"), **_CONFIRM}, ["project", "confirm"]),
        "write": True,
        "handler": lambda c, a: c.apps_restart(a["project"]),
    },
    {
        "name": "create_database",
        "description": "Create a managed database (postgres, mysql, mariadb or redis) reachable "
        "from the team's apps by its name. Daily backups are on by default.",
        "inputSchema": _schema(
            {
                "name": {"type": "string", "description": "3-32 chars: a-z, 0-9, hyphens"},
                "engine": {"type": "string", "enum": ["postgres", "mysql", "mariadb", "redis"]},
                "version": {"type": "string", "description": "Optional; default is the newest"},
                "environment_id": {
                    "type": "string",
                    "description": "Optional; create it in this environment "
                                   "(id from list_environments)",
                },
                **_CONFIRM,
            },
            ["name", "engine", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.db_create(
            a["name"], a["engine"], a.get("version"), environment_id=a.get("environment_id")
        ),
    },
    {
        "name": "backup_database",
        "description": "Start a backup of a database now (runs in the background).",
        "inputSchema": _schema(
            {"database_id": {"type": "string"}, **_CONFIRM}, ["database_id", "confirm"]
        ),
        "write": True,
        "handler": lambda c, a: c.db_backup(a["database_id"]),
    },
    {
        "name": "back_up_now",
        "description": "Start a backup of all apps of an environment now (runs in the background).",
        "inputSchema": _schema(
            {"environment_id": {"type": "string"}, **_CONFIRM}, ["environment_id", "confirm"]
        ),
        "write": True,
        "handler": lambda c, a: c.back_up_now(a["environment_id"]),
    },
    {
        "name": "link_database",
        "description": "Point an app's env var (DATABASE_URL by default) at a database with "
        "the reference ${{name.url}}, filled in on each deploy. The app and the database must "
        "be in the same environment.",
        "inputSchema": _schema(
            {
                "database_id": {"type": "string"},
                **_project_arg("App/project name"),
                "key": {"type": "string", "description": "Env var name (default DATABASE_URL)"},
                **_CONFIRM,
            },
            ["database_id", "project", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.db_link(
            a["database_id"], a["project"], a.get("key") or "DATABASE_URL"
        ),
    },
    {
        "name": "teardown_preview",
        "description": "Tear down a preview environment (its stack and URL).",
        "inputSchema": _schema(
            {"preview_id": {"type": "string", "description": "Preview id from list_previews"},
             **_CONFIRM},
            ["preview_id", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.delete_preview(a["preview_id"]),
    },
    {
        "name": "list_env_references",
        "description": "Services in an app's environment that its variables can reference as "
        "${{service.field}} (e.g. ${{shop-db.url}}), with each one's fields.",
        "inputSchema": _schema(_project_arg("App/project name"), ["project"]),
        "write": False,
        "handler": lambda c, a: c.deploy_references(a["project"]),
    },
    {
        "name": "set_env_var",
        "description": "Set an app environment variable (encrypted at rest; applied on next "
        "deploy). A value may reference a service in the app's environment as "
        "${{service.field}} (see list_env_references); it is filled in at deploy time.",
        "inputSchema": _schema(
            {
                **_project_arg("App/project name"),
                "key": {"type": "string"},
                "value": {"type": "string"},
                "is_secret": {"type": "boolean", "description": "Mask the value in listings"},
                **_CONFIRM,
            },
            ["project", "key", "value", "confirm"],
        ),
        "write": True,
        "handler": _set_env_var,
    },
    {
        "name": "mail_overview",
        "description": "List the tenant's mail domains and mailboxes (Mailcow inventory).",
        "inputSchema": _schema(),
        "write": False,
        "handler": lambda c, a: c.mail(),
    },
    {
        "name": "list_mail_aliases",
        "description": "List the tenant's mail aliases.",
        "inputSchema": _schema(),
        "write": False,
        "handler": lambda c, a: c.mail_aliases(),
    },
    {
        "name": "get_mail_dkim",
        "description": "Get the DKIM DNS record (name + TXT content) for a mail domain.",
        "inputSchema": _schema(
            {"domain": {"type": "string", "description": "Mail domain"}}, ["domain"]
        ),
        "write": False,
        "handler": lambda c, a: c.mail_dkim(a["domain"]),
    },
    {
        "name": "mail_domain",
        "description": (
            "One mail domain: its mailboxes and aliases, its DNS records checked against what mail "
            "needs, what the plan allows, and the webmail and IMAP/SMTP settings for people."
        ),
        "inputSchema": _schema(
            {"domain": {"type": "string", "description": "Mail domain"}}, ["domain"]
        ),
        "write": False,
        "handler": lambda c, a: c.mail_domain(a["domain"]),
    },
    {
        "name": "mail_records",
        "description": (
            "Check a mail domain's MX, SPF, DKIM and DMARC records: each is ok, missing, "
            "different or unknown, with the value wanted and the values found."
        ),
        "inputSchema": _schema(
            {"domain": {"type": "string", "description": "Mail domain"}}, ["domain"]
        ),
        "write": False,
        "handler": lambda c, a: {"domain": a["domain"], "records": c.mail_domain(a["domain"]).get("records", [])},
    },
    {
        "name": "create_mail_domain",
        "description": "Create a mail domain — provisions DKIM and MX/SPF/DMARC DNS automatically.",
        "inputSchema": _schema(
            {
                "domain": {"type": "string", "description": "Fully qualified mail domain"},
                "description": {"type": "string"},
                **_CONFIRM,
            },
            ["domain", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.create_mail_domain(
            a["domain"], description=str(a.get("description", ""))
        ),
    },
    {
        "name": "delete_mail_domain",
        "description": "Delete a mail domain and unregister its mailboxes (DNS records are kept).",
        "inputSchema": _schema(
            {"domain": {"type": "string", "description": "Mail domain"}, **_CONFIRM},
            ["domain", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.delete_mail_domain(a["domain"]),
    },
    {
        "name": "create_mail_alias",
        "description": "Create a mail alias (address → goto) on a domain the tenant owns.",
        "inputSchema": _schema(
            {
                "address": {"type": "string", "description": "Alias address (or @domain catchall)"},
                "goto": {"type": "string", "description": "Destination address(es), comma-separated"},
                **_CONFIRM,
            },
            ["address", "goto", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.create_mail_alias(a["address"], a["goto"]),
    },
    {
        "name": "delete_mail_alias",
        "description": "Delete a mail alias by id.",
        "inputSchema": _schema(
            {"alias_id": {"type": "integer", "description": "Alias id"}, **_CONFIRM},
            ["alias_id", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.delete_mail_alias(int(a["alias_id"])),
    },
    # Mailbox creation is deliberately NOT exposed over MCP: it would put a mailbox
    # password into the model's context/transcript. Use `tetra mail mailbox add`.
]


# Everything else a tool is given becomes part of an address of the API, where a slash or a
# question mark would lead somewhere the tool was never meant to go, such as a password.
_FREE_TEXT = frozenset({
    "address", "commit", "confirm", "description", "engine", "environment_id", "git_url", "goto",
    "key", "name", "path", "period", "ref", "repository", "value", "version",
})
_IN_ADDRESS = re.compile(r"[A-Za-z0-9@][\w.@:+-]*", re.ASCII)


def _unfit(arguments: dict, required: list[str]) -> str | None:
    """The first argument that can't be part of an address."""
    for name, value in arguments.items():
        if name in _FREE_TEXT or (value in (None, "") and name not in required):
            continue
        if not value and value != 0 or not _IN_ADDRESS.fullmatch(str(value)):
            return name
    return None


def _tool_error(message: str) -> dict:
    return {"content": [{"type": "text", "text": message}], "isError": True}


_READS_ONLY = (
    "Write tools are disabled on this server — the operator must restart it "
    "with `tetra mcp serve --allow-writes` to enable them."
)


def changes_something(name: object) -> bool:
    """Whether the tool with this name changes something, so that looking isn't enough for it."""
    return any(tool["name"] == name and tool["write"] for tool in _TOOLS)


class MCPServer:
    """Protocol-pure MCP message handler. Transports: :func:`serve_stdio`, and the panel's
    ``/mcp`` in ``app/modules/mcp/address.py``. ``refusal`` is what a tool that changes something
    answers when changes aren't allowed."""

    def __init__(
        self, client: TetraClient, *, allow_writes: bool = False, refusal: str = _READS_ONLY
    ) -> None:
        self.client = client
        self.allow_writes = allow_writes
        self.refusal = refusal

    def visible_tools(self) -> list[dict]:
        return [tool for tool in _TOOLS if self.allow_writes or not tool["write"]]

    def handle_message(self, message: dict) -> dict | None:
        """Handle one JSON-RPC message; returns the response, or None for notifications."""
        method = message.get("method", "")
        message_id = message.get("id")
        if message_id is None:  # notifications (e.g. notifications/initialized) get no reply
            return None
        params = message.get("params")
        if not isinstance(params, dict):
            params = {}
        if method == "initialize":
            requested = params.get("protocolVersion")
            return self._result(message_id, {
                "protocolVersion": requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": _SERVER_INFO,
            })
        if method == "ping":
            return self._result(message_id, {})
        if method == "tools/list":
            return self._result(message_id, {
                "tools": [
                    {"name": t["name"], "description": t["description"],
                     "inputSchema": t["inputSchema"],
                     "annotations": {"readOnlyHint": not t["write"]}}
                    for t in self.visible_tools()
                ]
            })
        if method == "tools/call":
            return self._result(
                message_id, self._call(params.get("name", ""), params.get("arguments") or {})
            )
        return {
            "jsonrpc": "2.0", "id": message_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    @staticmethod
    def _result(message_id: Any, result: dict) -> dict:
        return {"jsonrpc": "2.0", "id": message_id, "result": result}

    def _call(self, name: str, arguments: dict) -> dict:
        tool = next((t for t in _TOOLS if t["name"] == name), None)
        if tool is None:
            return _tool_error(f"Unknown tool: {name}")
        if not isinstance(arguments, dict):
            return _tool_error("Arguments must be an object.")
        if tool["write"]:
            if not self.allow_writes:
                return _tool_error(self.refusal)
            if arguments.get("confirm") is not True:
                return _tool_error(
                    "This tool changes live infrastructure. Get the human operator's approval, "
                    "then re-call it with confirm=true."
                )
        if unfit := _unfit(arguments, tool["inputSchema"].get("required", [])):
            return _tool_error(f"Invalid argument: {unfit} is not an id or a name.")
        try:
            payload = tool["handler"](self.client, arguments)
        except TetraError as exc:
            return _tool_error(str(exc))
        except httpx.TimeoutException:
            return _tool_error(
                "No answer yet. The work may still be going on, so look at the result before "
                "trying again."
            )
        except httpx.HTTPError as exc:
            return _tool_error(f"Tetra can't be reached: {exc}")
        except KeyError as exc:
            return _tool_error(f"Missing required argument: {exc.args[0]}")
        except (ValueError, TypeError) as exc:
            # Bad-typed arguments (e.g. a non-numeric alias_id) must come back as a
            # tool error, not kill the stdio loop.
            return _tool_error(f"Invalid argument: {exc}")
        text = payload if isinstance(payload, str) else json.dumps(payload, indent=2, default=str)
        return {"content": [{"type": "text", "text": text}], "isError": False}


def serve_stdio(
    client: TetraClient,
    *,
    allow_writes: bool = False,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
) -> None:
    """Run the newline-delimited JSON-RPC loop until stdin closes."""
    server = MCPServer(client, allow_writes=allow_writes)
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue  # MCP stdio: ignore anything that isn't a JSON-RPC message
        response = server.handle_message(message)
        if response is not None:
            stdout.write(json.dumps(response) + "\n")
            stdout.flush()
