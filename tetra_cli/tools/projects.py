"""Teams, projects and what is in them."""

from typing import Any

from tetra_cli.tools.arguments import schema

TOOLS: list[dict[str, Any]] = [
    # Workspace hierarchy (team → project → environment → app). Read-only by design:
    # creating, moving and deleting stays with the dashboard and CLI (ADR 0012), and the
    # platform-wide app list is an admin surface, so it is not exposed either.
    {
        "name": "list_teams",
        "description": "Teams the caller can see (their own; platform admins see all).",
        "inputSchema": schema(),
        "write": False,
        "handler": lambda c, a: c.teams(),
    },
    {
        "name": "get_team",
        "description": "One team with counts of projects, environments, apps and members.",
        "inputSchema": schema({"team": {"type": "string", "description": "Team slug or id"}}, ["team"]),
        "write": False,
        "handler": lambda c, a: c.team_detail(a["team"]),
    },
    {
        "name": "list_team_projects",
        "description": "A team's projects with environment and app counts.",
        "inputSchema": schema({"team": {"type": "string", "description": "Team slug or id"}}, ["team"]),
        "write": False,
        "handler": lambda c, a: c.team_projects(a["team"]),
    },
    {
        "name": "list_environments",
        "description": "A project's environments (production, staging, preview) with app counts.",
        "inputSchema": schema(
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
        "inputSchema": schema(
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
        "name": "get_project_service",
        "description": (
            "How one app of a project is doing: what is live of it and since when, whether a new "
            "version is on its way, what is wrong with it (service.problems: it keeps crashing, a part "
            "stopped, its newest deployment failed), its address and the parts it is made of. Changes nothing."
        ),
        "inputSchema": schema(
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
            "A project as a map: each app and database with its state and its problems (it keeps crashing, a "
            "part stopped, its newest deployment failed and which version still runs), "
            "the names of its data, and which app uses which database through which variables (names only, "
            "never values). Changes nothing."
        ),
        "inputSchema": schema(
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
        "inputSchema": schema(
            {"project": {"type": "string", "description": "The project's slug"}}, required=["project"]
        ),
        "write": False,
        "handler": lambda c, a: c.project_security(a["project"]),
    },
    {
        "name": "security_overview",
        "description": (
            "Security of all projects: what to put right in each, whether anybody watches for attacks, and how many "
            "there were, on which apps and of what kind. Nobody is blocked. Changes nothing."
        ),
        "inputSchema": schema({
            "period": {"type": "string", "enum": ["24h", "7d", "30d", "90d"], "description": "7d when left out"},
        }),
        "write": False,
        "handler": lambda c, a: {
            "to_put_right": c.security(), "attacks": c.attacks_summary(period=a.get("period") or "7d"),
        },
    },
    {
        "name": "security_attacks",
        "description": (
            "The attacks on apps, the newest first, 50 at a time: when, from which address and country, what was "
            "tried and on which app. For owners and admins of the team. Changes nothing."
        ),
        "inputSchema": schema({
            "project": {"type": "string", "description": "The project's slug. Leave out for all"},
            "period": {"type": "string", "enum": ["24h", "7d", "30d", "90d"], "description": "7d when left out"},
            "page": {"type": "integer", "description": "1 when left out"},
        }),
        "write": False,
        "handler": lambda c, a: c.attacks(
            project=a.get("project") or "", period=a.get("period") or "7d", page=a.get("page") or 1
        ),
    },
    {
        "name": "project_mail",
        "description": (
            "A project's mail domains with their mailbox and alias counts, the account's mail domains "
            "that belong to no project, and domains of the project's apps where mail can be set up."
        ),
        "inputSchema": schema(
            {"project": {"type": "string", "description": "The project's slug"}}, required=["project"]
        ),
        "write": False,
        "handler": lambda c, a: c.project_mail(a["project"]),
    },
    {
        "name": "project_dns",
        "description": (
            "A project's domains, where the DNS of each is kept, and for one of them the name servers "
            "to set and those the internet has now. Its records are in dns_records, each with what it is for."
        ),
        "inputSchema": schema(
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
        "inputSchema": schema(
            {"project": {"type": "string", "description": "The project's slug"}}, required=["project"]
        ),
        "write": False,
        "handler": lambda c, a: c.project_storage(a["project"]),
    },
    {
        "name": "list_api_tokens",
        "description": "List the caller's personal API tokens (metadata only — no secrets). "
                       "Creating/revoking tokens is deliberately human-only (secret reveal + "
                       "account security), so those are not exposed here.",
        "inputSchema": schema(),
        "write": False,
        "handler": lambda c, a: c.list_tokens(),
    },
    {
        "name": "two_factor_status",
        "description": "Whether the caller's account has TOTP two-factor auth enabled (and how "
                       "many backup codes remain). Enabling/disabling 2FA is deliberately "
                       "human-only (authenticator enrollment + password re-verification).",
        "inputSchema": schema(),
        "write": False,
        "handler": lambda c, a: c.two_factor_status(),
    },
    {
        "name": "list_plugins",
        "description": "For platform admins: their team's plugins and whether each is on. The tools of "
                       "a plugin that is off answer 404 with the reason. Switching plugins is done by a "
                       "person, in the dashboard or the CLI.",
        "inputSchema": schema(),
        "write": False,
        "handler": lambda c, a: c.plugins(),
    },
    {
        "name": "plugin_settings",
        "description": "For platform admins: what their team set for one plugin, by the setting's key. "
                       "`list_plugins` says what each setting is. Changing them is done by a person.",
        "inputSchema": schema({"plugin": {"type": "string", "description": "The plugin's key"}}, ["plugin"]),
        "write": False,
        "handler": lambda c, a: c.plugin_settings(a["plugin"]),
    },
]
