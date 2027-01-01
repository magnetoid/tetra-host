"""How everything is doing: usage, visitors, errors, uptime and alerts."""

import argparse
from typing import Any

from tetra_cli import panel
from tetra_cli.client import TetraError
from tetra_cli.output import c, die, print_table, size_text, status_color
from tetra_cli.tools.monitoring import ANALYTICS_BY


def cmd_dashboard(args: argparse.Namespace) -> int:
    data = panel.client().dashboard()
    m = data.get("metrics", {})
    print(c("Metrics", "1") + f"  projects={m.get('projects')} unhealthy={m.get('unhealthy_projects')} "
          f"mail_domains={m.get('mail_domains')} dns_zones={m.get('dns_zones')} admins={m.get('admins')}")
    rows = [[p["name"], status_color(p["status"]), p.get("detail", "")] for p in data.get("providers", [])]
    print_table(["PROVIDER", "STATUS", "DETAIL"], rows)
    return 0


ANALYTICS_COUNTS = {
    "page": "VIEWS", "source": "VISITS", "country": "VISITORS", "device": "VISITORS", "robot": "REQUESTS",
    "failed": "REQUESTS",
}
NOT_COUNTED = (
    "Nothing counted yet. An app deployed before the panel counted requests starts with its next deployment."
)


def cmd_analytics(args: argparse.Namespace) -> int:
    client = panel.client()
    if args.csv:
        print(client.analytics_report(app=args.project, period=args.period, as_csv=True), end="")
        return 0
    if args.by:
        return _print_analytics_by(client.analytics_report(app=args.project, period=args.period), args.by)
    if not args.project:
        return _print_all_analytics(client.analytics(period=args.period))
    data = client.app_analytics(args.project, period=args.period)
    s = data.get("summary", {})
    print(
        c(f"Analytics ({data.get('period')})", "1")
        + f"  requests={s.get('requests')}  robots={s.get('robots')}  failed={s.get('failed')}"
        f"  visitors={s.get('visitors')}  pageviews={s.get('pageviews')}"
        f"  bounce={s.get('bounce_rate')}%  avg={s.get('avg_seconds')}s"
    )
    pages = data.get("top_pages", [])
    if pages:
        print_table(
            ["TOP PAGE", "VIEWS"], [[p.get("label", ""), str(p.get("count", 0))] for p in pages]
        )
    refs = data.get("top_referrers", [])
    if refs:
        print_table(
            ["TOP REFERRER", "VISITS"],
            [[r.get("label", ""), str(r.get("count", 0))] for r in refs],
        )
    if not data.get("counted"):
        print(c(NOT_COUNTED, "90"))
    cloudflare = client.app_at_cloudflare(args.project, period=args.period)
    if cloudflare["note"]:
        print(c(cloudflare["note"], "33"))
    if cloudflare["domains"]:
        print_table(
            ["AT CLOUDFLARE", "SINCE", "REQUESTS", "CACHED", "VISITORS A DAY", "THREATS"],
            [[d["domain"], d["since"], str(d["requests"]), str(d["cached"]), str(d["visitorsADay"]),
              str(d["threats"])] for d in cloudflare["domains"]],
        )
    return 0


def _print_analytics_by(seen: dict, by: str) -> int:
    def total(name: str) -> str:
        changed = seen["change"].get(name)
        return f"{name}={seen['totals'][name]}" + ("" if changed is None else f" ({changed:+d}%)")

    print(c(f"Analytics ({seen['period']})", "1") + "".join(
        f"  {total(name)}" for name in ("visitors", "pageviews", "requests", "failed")
    ))
    rows = [[row["label"] or "Unknown", str(row["count"])] for row in seen[ANALYTICS_BY[by]]]
    print_table([by.upper(), ANALYTICS_COUNTS[by]], rows)
    if by == "country" and rows:
        print(c("IP Geolocation by DB-IP (https://db-ip.com)", "90"))
    if not seen["counted"]:
        print(c(NOT_COUNTED, "90"))
    return 0


def _print_all_analytics(data: dict) -> int:
    print(
        c(f"Analytics ({data['period']})", "1")
        + f"  requests={data['requests']}  visitors={data['visitors']}  pageviews={data['pageviews']}"
    )
    rows = [
        [project["name"], app["name"], app["address"], str(app["requests"]), str(app["visitors"]), str(app["pageviews"]),
         "" if app["counted"] else "not counted yet"]
        for project in data["projects"] for app in project["apps"]
    ]
    print_table(["PROJECT", "APP", "ADDRESS", "REQUESTS", "VISITORS", "VIEWS", ""], rows)
    if any(row[-1] for row in rows):
        print(c(NOT_COUNTED, "90"))
    return 0


def cmd_errors(args: argparse.Namespace) -> int:
    data = panel.client().app_errors(args.project)
    if not data.get("configured"):
        return die("error tracking is not configured on this platform (set GLITCHTIP_URL).")
    if not data.get("ready"):
        print(c(data.get("reason", "Error tracking is not ready for this project."), "33"))
        return 0
    issues = data.get("issues", [])
    if not issues:
        print(c("No unresolved issues 🎉", "32"))
    else:
        rows = [
            [
                (i.get("level", "") or "")[:7],
                str(i.get("count", 0)),
                (i.get("title", "") or "")[:60],
            ]
            for i in issues
        ]
        print_table(["LEVEL", "COUNT", "TITLE"], rows)
    dsn = data.get("dsn", "")
    if dsn:
        print(c("\nDSN:", "90") + f" {dsn}")
    return 0


def _print_measured(use: dict) -> None:
    def size(n: int | None, none: str = "-") -> str:
        return none if n is None else size_text(n)

    def cpu(n: int | None, none: str = "-") -> str:
        return none if n is None else f"{n / 1000:.2f}"

    memory, disk, ai = use["memory"], use["disk"], use["ai"]["total"]
    most = f" ({size_text(memory['most'])} at most)" if memory["most"] is not None else ""
    missing = f" ({disk['missing']} not measured yet)" if disk["missing"] else ""
    print(
        c(f"Used ({use['period']})", "1")
        + f"  memory {size(memory['average'], 'unknown')}{most}"
        f"  processor {cpu(use['cpu']['average'], 'unknown')} CPU  disk {size(disk['now'], 'unknown')}{missing}"
        f"  traffic {size(use['traffic']['total'], 'unknown')}" + (f"  AI ${ai / 1e6:.2f}" if ai is not None else "")
    )
    rows = [
        [project["name"], s["name"] + ("" if s["environment"] == "Production" else f" ({s['environment']})"),
         size(s["memory"]), cpu(s["cpu"]), size(s["disk"]), size(s["traffic"])]
        for project in use["projects"] for s in project["services"]
    ]
    if gone := use["removed"]:
        rows.append(["(removed since)", "", size(gone["memory"]), cpu(gone["cpu"]), "-", size(gone["traffic"])])
    if rows:
        print_table(["PROJECT", "SERVICE", "MEMORY", "CPU", "DISK", "TRAFFIC"], rows)
    print()


def cmd_usage(args: argparse.Namespace) -> int:
    if args.account == "":
        return die("name the account: tetra usage --account SLUG")
    client = panel.client()
    if args.account:
        _print_measured(client.measured_usage(period=args.period, account=args.account))
        return 0
    try:
        _print_measured(client.measured_usage(period=args.period))
    except TetraError as exc:
        if exc.status != 404:
            raise
        print(c("This panel doesn't measure what apps use.", "33"))
    data = client.usage()

    def used(what: str) -> str:
        """What the mail server didn't say is unknown, not 0."""
        n = data.get(f"{what}_used", 0)
        return f"{'unknown' if n is None else n}/{data.get(f'{what}_limit', 0)}"

    plan = data.get("plan_key", "") or "free"
    print(c(f"Plan: {plan}", "1"))
    rows = [
        ["apps", f"{data.get('apps_used', 0)}/{data.get('apps_limit', 0)}", "enforced"],
        ["cpu", f"{data.get('cpu_millicores_used', 0)}/{data.get('cpu_millicores_limit', 0)} mc", "advisory"],
        ["mem", f"{data.get('mem_mb_used', 0)}/{data.get('mem_mb_limit', 0)} MB", "advisory"],
        ["disk", f"{data.get('disk_mb_used', 0)}/{data.get('disk_mb_limit', 0)} MB", "advisory"],
        ["domains", f"{data.get('domains_used', 0)}/{data.get('domains_limit', 0)}", "advisory"],
        ["mailboxes", used("mailboxes"), "enforced"],
        ["mail storage", f"{used('mail_storage_mb')} MB", "enforced"],
    ]
    print_table(["RESOURCE", "USED/LIMIT", "STATUS"], rows)
    return 0


def cmd_notifications_list(args: argparse.Namespace) -> int:
    rows = panel.client().list_notifications()
    if not isinstance(rows, list) or not rows:
        print(c("no notification channels", "90"))
        return 0
    for row in rows:
        state = c("on", "32") if row.get("enabled") else c("off", "31")
        last = row.get("last_status") or "never sent"
        print(
            f"{c(str(row.get('id', ''))[:8], '1;36')}  {row.get('name', '')}  [{state}]  "
            f"{c(row.get('events', '*'), '33')}  {c(row.get('url', ''), '90')}  ({last})"
        )
    return 0


def cmd_notifications_create(args: argparse.Namespace) -> int:
    result = panel.client().create_notification(args.name, args.url, args.events)
    secret = result.get("secret", "") if isinstance(result, dict) else ""
    print(c("✓", "32") + f" created notification channel '{args.name}'")
    if secret:
        print(c("  signing secret (shown once — configure it on your receiver to verify signatures):", "1;33"))
        print(f"  {c(secret, '1;36')}")
    return 0


def cmd_notifications_rm(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = panel.whole_id(args.channel_id, "channel", client.list_notifications)
    client.delete_notification(wanted)
    print(c("✓", "32") + f" deleted channel {args.channel_id[:8]}")
    return 0


def cmd_notifications_test(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = panel.whole_id(args.channel_id, "channel", client.list_notifications)
    result = client.test_notification(wanted)
    ok = isinstance(result, dict) and result.get("ok")
    label = result.get("status", "") if isinstance(result, dict) else ""
    if ok:
        print(c("✓", "32") + f" test delivered ({label})")
        return 0
    print(c("✗", "31") + f" delivery failed: {label}")
    return 1


def _uptime_dot(status: str) -> str:
    return {"up": c("● up", "32"), "down": c("● down", "31")}.get(status, c("○ unknown", "90"))


def cmd_monitors_list(args: argparse.Namespace) -> int:
    rows = panel.client().list_monitors()
    rows = panel.in_project(rows if isinstance(rows, list) else [], args.project)
    if not rows:
        print(c("no uptime monitors" + (f" in {args.project}" if args.project else ""), "90"))
        return 0
    for row in rows:
        latency = f"{row.get('last_latency_ms', 0)}ms" if row.get("last_checked_at") else "—"
        print(
            f"{c(str(row.get('id', ''))[:8], '1;36')}  {_uptime_dot(row.get('status', ''))}  "
            f"{row.get('name', '')}  {c(row.get('url', ''), '90')}  ({latency})"
            f"{panel.project_note(row)}"
        )
    return 0


def cmd_monitors_create(args: argparse.Namespace) -> int:
    result = panel.client().create_monitor(args.name, args.url, project=args.project)
    mid = result.get("id", "") if isinstance(result, dict) else ""
    where = f" in {args.project}" if args.project else ""
    print(c("✓", "32") + f" created monitor '{args.name}' ({mid[:8]}){where}")
    return 0


def cmd_monitors_move(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = panel.whole_id(args.monitor_id, "monitor", client.list_monitors)
    result = client.move_monitor(wanted, args.project)
    name = result.get("name", args.monitor_id) if isinstance(result, dict) else args.monitor_id
    print(c("✓", "32") + f" monitor '{name}' is now in {args.project}")
    return 0


def cmd_monitors_rm(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = panel.whole_id(args.monitor_id, "monitor", client.list_monitors)
    client.delete_monitor(wanted)
    print(c("✓", "32") + f" deleted monitor {args.monitor_id[:8]}")
    return 0


def cmd_monitors_check(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = panel.whole_id(args.monitor_id, "monitor", client.list_monitors)
    result = client.check_monitor(wanted)
    status = result.get("status", "") if isinstance(result, dict) else ""
    detail = result.get("last_detail", "") if isinstance(result, dict) else ""
    print(f"{_uptime_dot(status)}  {c(detail, '90')}")
    return 0 if status == "up" else 1


def add_to(commands: Any) -> None:
    commands.add_parser("dashboard", help="show platform metrics").set_defaults(func=cmd_dashboard)

    sp = commands.add_parser("usage", help="what your apps really use, by project, and what your plan allows")
    sp.add_argument("--period", default="7d", choices=["24h", "7d", "30d"])
    sp.add_argument("--account", metavar="SLUG", help="of another account (platform admins)")
    sp.set_defaults(func=cmd_usage)

    sp = commands.add_parser("analytics", help="requests and visitors of all your apps, or of one with its top pages")
    sp.add_argument("project", nargs="?", default="", help="an app's name; leave out for all of them")
    sp.add_argument("--period", default="7d", choices=["24h", "7d", "30d", "90d", "12m"])
    sp.add_argument("--by", choices=list(ANALYTICS_BY), help="how much came from each, and what changed")
    sp.add_argument("--csv", action="store_true", help="everything as CSV (for export/piping)")
    sp.set_defaults(func=cmd_analytics)

    sp = commands.add_parser("errors", help="show an engine app's unresolved errors (GlitchTip)")
    sp.add_argument("project", help="engine app (compose project) name")
    sp.set_defaults(func=cmd_errors)

    monitors = commands.add_parser(
        "monitors", help="HTTP uptime monitors (probed each minute; alert on down/up)"
    ).add_subparsers(dest="monitors_cmd", required=True)
    sp = monitors.add_parser("list", help="list uptime monitors")
    sp.add_argument("--project", default="", help=panel.PROJECT_FILTER_HELP)
    sp.set_defaults(func=cmd_monitors_list)
    sp = monitors.add_parser("create", help="add a monitor for a URL")
    sp.add_argument("name", help="a label, e.g. 'marketing-site'")
    sp.add_argument("url", help="the URL to probe")
    sp.add_argument("--project", default="", help="the project it belongs to, by its address")
    sp.set_defaults(func=cmd_monitors_create)
    sp = monitors.add_parser("move", help="put a monitor of no project into a project")
    sp.add_argument("monitor_id")
    sp.add_argument("--project", required=True, help="the project, by its address")
    sp.set_defaults(func=cmd_monitors_move)
    sp = monitors.add_parser("rm", help="delete a monitor by id")
    sp.add_argument("monitor_id")
    sp.set_defaults(func=cmd_monitors_rm)
    sp = monitors.add_parser("check", help="probe a monitor now")
    sp.add_argument("monitor_id")
    sp.set_defaults(func=cmd_monitors_check)

    notif = commands.add_parser(
        "notifications", help="outbound webhook notifications (deploy events → Slack/Discord/custom)"
    ).add_subparsers(dest="notif_cmd", required=True)
    notif.add_parser("list", help="list notification channels").set_defaults(func=cmd_notifications_list)
    sp = notif.add_parser("create", help="add a webhook channel (signing secret shown once)")
    sp.add_argument("name", help="a label, e.g. 'team-slack'")
    sp.add_argument("url", help="the webhook URL to POST events to")
    sp.add_argument("--events", default="*", help="comma-separated event types, or '*' for all (default)")
    sp.set_defaults(func=cmd_notifications_create)
    sp = notif.add_parser("rm", help="delete a channel by id")
    sp.add_argument("channel_id")
    sp.set_defaults(func=cmd_notifications_rm)
    sp = notif.add_parser("test", help="send a test event to a channel")
    sp.add_argument("channel_id")
    sp.set_defaults(func=cmd_notifications_test)
