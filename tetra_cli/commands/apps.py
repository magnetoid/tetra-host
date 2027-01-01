"""Apps from the catalog, previews and scheduled jobs."""

import argparse
import sys
from typing import Any

from tetra_cli import panel
from tetra_cli.client import TetraError
from tetra_cli.output import c, die, print_table, size_text, status_color


def cmd_jobs_list(args: argparse.Namespace) -> int:
    rows = panel.client().jobs_list()
    rows = panel.in_project(rows if isinstance(rows, list) else [], args.project)
    if not rows:
        print(c("no scheduled jobs" + (f" in {args.project}" if args.project else ""), "90"))
        return 0
    for j in rows:
        state = c("paused", "33") if not j.get("enabled") else c("on", "32")
        last = j.get("last_status") or "—"
        tint = {"ok": "32", "error": "31"}.get(last, "90")
        print(f"{c(j.get('id', '')[:8], '1;36')}  {j.get('name', '')}  {c(j.get('cron', ''), '35')}"
              f"  {j.get('method', '')} {c(j.get('url', ''), '90')}  [{state}]  last {c(last, tint)}"
              f"{panel.project_note(j)}")
    return 0


def cmd_jobs_create(args: argparse.Namespace) -> int:
    r = panel.client().jobs_create(
        args.name, args.cron, args.url, method=args.method, project=args.project
    )
    if not isinstance(r, dict):
        return die("could not create job")
    where = f" in {args.project}" if args.project else ""
    print(c("✓ job created", "1;32") + f"  {r.get('name', '')} ({r.get('cron', '')}){where}")
    return 0


def cmd_jobs_move(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = panel.whole_id(args.job_id, "job", client.jobs_list)
    r = client.jobs_move(wanted, args.project)
    name = r.get("name", args.job_id) if isinstance(r, dict) else args.job_id
    print(c("✓", "32") + f" job '{name}' is now in {args.project}")
    return 0


def cmd_jobs_rm(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = panel.whole_id(args.job_id, "job", client.jobs_list)
    client.jobs_delete(wanted)
    print(c("✓", "32") + f" job {args.job_id} deleted")
    return 0


def cmd_apps_catalog(args: argparse.Namespace) -> int:
    data = panel.client().apps_catalog(search=args.search, category=args.category)
    rows = [
        [t["slug"], t.get("name", ""), t.get("category", ""), ", ".join(t.get("tags", [])[:3])]
        for t in data
    ]
    print_table(["SLUG", "NAME", "CATEGORY", "TAGS"], rows)
    print(c(f"  {len(data)} apps", "90"))
    return 0


def cmd_apps_search(args: argparse.Namespace) -> int:
    apps = panel.client().marketplace(" ".join(args.words), args.category or "")["apps"]
    if apps:
        print_table(["APP", "NAME", "CATEGORY"], [[app["id"], app["name"], app["category"]] for app in apps])
    print(c(f"  {len(apps)} app{'' if len(apps) == 1 else 's'}", "90"))
    return 0


def cmd_apps_popular(args: argparse.Namespace) -> int:
    client = panel.client()
    if args.hide or args.unhide:
        print(client.marketplace_hide(args.hide or args.unhide, bool(args.hide))["message"])
        return 0
    found = client.marketplace_popular()
    if not found["counted_at"]:
        print("Nothing was counted yet. The first count is made within an hour.")
        return 0
    apps = found[args.list]
    if apps:
        rows = [
            [str(place), app["repo"], str(app["stars"]), "" if app["gained"] is None else f"{app['gained']:+}", app["app"] or ""]
            for place, app in enumerate(apps, 1)
        ]
        print_table(["", "ON GITHUB", "STARS", "IN A DAY", "APP"], rows)
    else:
        print("Today's list needs two counts, a day apart.")
    if any(app["app"] for app in apps):
        print(c("  What has a name under APP can be installed: tetra apps show APP", "90"))
    if found["hidden"]:
        print(c(f"  Hidden: {', '.join(found['hidden'])}", "90"))
    return 0


def _port(port: dict) -> str:
    where = port["server"] or f"a free port for {port['app']}"
    return f"{where}{' (UDP)' if port['protocol'] == 'udp' else ''}"


def cmd_apps_show(args: argparse.Namespace) -> int:
    app = panel.client().marketplace_app(args.app)
    print(c(app["name"], "1") + c(f"  {app['category']}", "90"))
    print(app["description"])
    if app["documentation"]:
        print(app["documentation"])
    print(f"Comes from {app['source']}")
    for kind in app["kinds"]:
        said = ", ".join(filter(None, [kind["label"], "recommended" if len(app["kinds"]) > 1 and kind["recommended"] else ""]))
        print("\n" + c(kind["slug"], "36") + (f"  {said}" if said else ""))
        print("  Parts   " + ", ".join(f"{p['name']} {p['version'] or '(newest when installed)'}" for p in kind["parts"]))
        print(f"  Memory  up to {size_text(kind['memory_mb'] * 1024**2)}")
        print("  Opens   " + (", ".join(map(_port, kind["ports"])) or "nothing besides its address"))
    print(c(f"\nInstall it with: tetra apps install {app['kinds'][0]['slug']} --project PROJECT", "90"))
    return 0


def cmd_apps_list(args: argparse.Namespace) -> int:
    data = panel.client().apps()
    rows = [
        [a["project"], a.get("name", ""), status_color(a.get("status", "unknown")), a.get("domain", "")]
        for a in data
    ]
    print_table(["PROJECT", "NAME", "STATUS", "DOMAIN"], rows)
    return 0


def cmd_apps_install(args: argparse.Namespace) -> int:
    if args.new_project and (args.project or args.env):
        raise TetraError("Use --project or --new-project, not both.")
    client = panel.client()
    result = client.apps_install(
        args.slug, name=args.name, domain=args.domain,
        environment_id=panel.placement(client, args), new_project=args.new_project, wait=False,
    )
    # A panel from before this was followed answers when it is done, without one.
    if deployment_id := result.get("deployment_id") if isinstance(result, dict) else "":
        ended = panel.follow_deployment(client, deployment_id)
        if ended["status"] != "ready":
            code = die(ended.get("error") or "the installation failed")
            if result.get("placed_in"):
                print(c(f"its project is there: try again with --project {result['placed_in']}", "90"), file=sys.stderr)
            return code
        result["message"] = "App installed."
    project = result.get("project", "") if isinstance(result, dict) else ""
    print(c("✓", "32") + f" {result.get('message', 'installed') if isinstance(result, dict) else 'installed'}"
          + (f"  project={project}" if project else ""))
    if isinstance(result, dict) and result.get("domain"):
        print(c(f"  {result['domain']}", "90"))
    return 0


def cmd_apps_start(args: argparse.Namespace) -> int:
    panel.client().apps_start(args.project)
    print(c("✓", "32") + f" started {args.project}")
    return 0


def cmd_apps_stop(args: argparse.Namespace) -> int:
    panel.client().apps_stop(args.project)
    print(c("✓", "32") + f" stopped {args.project}")
    return 0


def cmd_apps_restart(args: argparse.Namespace) -> int:
    panel.client().apps_restart(args.project)
    print(c("✓", "32") + f" restarted {args.project}")
    return 0


def cmd_apps_volumes(args: argparse.Namespace) -> int:
    if args.action:
        return _change_volume(args)
    result = panel.client().apps_volumes(args.project)
    mounts = result.get("mounts", []) if isinstance(result, dict) else []
    volumes = result.get("volumes", []) if isinstance(result, dict) else []
    if not mounts and not volumes:
        print(c("no volumes or mounts", "90"))
        return 0
    for m in mounts:
        mode = "ro" if m.get("read_only") else "rw"
        name = m.get("name") or f"({m.get('type', '')})"
        print(f"{m.get('service', ''):<16} {name:<32} {m.get('destination', '')}  {c(mode, '90')}")
    if volumes:
        print("\nFolders the app keeps through its deploys:")
    for v in volumes:
        if not v["attached"]:
            state = "Not used by the app"
        elif v["in_use"] is None:
            state = "unknown"
        else:
            state = "in use" if v["in_use"] else "from the next deploy"
        print(f"{v['name']:<16} {v['path']:<32} {c(state, '90')}")
    return 0


def _change_volume(args: argparse.Namespace) -> int:
    app, name, path = args.project, args.name, args.path
    if not name or bool(path) != (args.action in ("add", "move")):
        needs = "NAME PATH" if args.action in ("add", "move") else "NAME"
        return die(f"say: tetra apps volumes {app} {args.action} {needs}")
    client = panel.client()
    if args.action == "delete":
        if not args.yes:
            if not sys.stdin.isatty():
                return die("add --yes to delete the volume and its files without a question")
            if input(f"This deletes the files of '{name}'. Type its name to go on: ").strip() != name:
                return die("that isn't the volume's name, so nothing was deleted")
        client.app_volume_delete(app, name)
        print(c("✓", "32") + f" deleted {name} and its files")
        return 0
    if args.action == "add":
        client.app_volume_add(app, name, path)
        print(c("✓", "32") + f" {name} keeps {path}. Files that are in it now come along.")
    elif args.action == "move":
        client.app_volume_change(app, name, path=path)
        print(c("✓", "32") + f" {name} keeps {path}")
    else:
        client.app_volume_change(app, name, attached=args.action == "attach")
        print(c("✓", "32") + (f" {name} is attached again" if args.action == "attach" else
                             f" {name} is detached. Its files stay, but aren't backed up any more."))
    print(f"The change applies at the next deploy. Run: tetra deploys redeploy {app}")
    return 0


def cmd_apps_rm(args: argparse.Namespace) -> int:
    panel.client().apps_rm(args.project, volumes=args.volumes)
    print(c("✓", "32") + f" removed {args.project}")
    return 0


def cmd_apps_logs(args: argparse.Namespace) -> int:
    result = panel.client().apps_logs(
        args.project, lines=args.lines, period=args.period, times=args.times
    )
    print(result.get("logs", "") if isinstance(result, dict) else result)
    return 0


def cmd_apps_compute(args: argparse.Namespace) -> int:
    result = panel.client().apps_compute(args.project)
    if not isinstance(result, dict):
        return die("unexpected response")
    samples = result.get("samples", [])
    if not samples:
        print(c("no running containers", "90"))
        return 0
    print(c(f"{result.get('project', '')}: {result.get('cpu_percent', 0)}% CPU · {result.get('mem_used_mb', 0)} MB", "1;36"))
    for s in samples:
        print(
            f"  {s.get('name', '')}  "
            f"cpu {s.get('cpu_percent', 0)}%  "
            f"mem {s.get('mem_used_mb', 0)}/{s.get('mem_limit_mb', 0)}MB ({s.get('mem_percent', 0)}%)  "
            f"net ↓{s.get('net_rx_mb', 0)}/↑{s.get('net_tx_mb', 0)}MB  "
            f"pids {s.get('pids', 0)}"
        )
    return 0


def cmd_previews_list(args: argparse.Namespace) -> int:
    rows = panel.client().previews(project=args.project)
    if not isinstance(rows, list) or not rows:
        print(c("no preview environments", "90"))
        return 0
    for preview in rows:
        print(
            f"{c(preview.get('id', '')[:8], '1;36')}  {preview.get('project', '')}"
            f"  @{preview.get('branch', '')}  {c('https://' + preview.get('domain', ''), '4;36')}"
        )
    return 0


def cmd_previews_rm(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = panel.whole_id(args.preview_id, "preview", client.previews)
    client.delete_preview(wanted)
    print(c("✓", "32") + " preview torn down")
    return 0


def add_to(commands: Any) -> None:
    # Naming (ADR 0019): everything in an environment is a service, of type git repository
    # (app), database or template. `tetra templates` is the template catalog; `apps catalog`
    # and `apps install` stay as aliases for existing scripts.
    templates = commands.add_parser(
        "templates", help="ready-made stacks (e.g. WordPress + MySQL) to add as a service"
    ).add_subparsers(dest="templates_cmd", required=True)
    sp = templates.add_parser("list", help="browse the template catalog")
    sp.add_argument("--search")
    sp.add_argument("--category")
    sp.set_defaults(func=cmd_apps_catalog)
    sp = templates.add_parser("install", help="add a template as a service (e.g. wordpress-with-mariadb)")
    sp.add_argument("slug")
    sp.add_argument("--name")
    sp.add_argument("--domain")
    panel.add_placement_args(sp)
    sp.add_argument("--new-project", metavar="NAME", help="make a project of this name for it")
    sp.set_defaults(func=cmd_apps_install)

    apps = commands.add_parser("apps", help="control running app services (start, stop, logs, …)").add_subparsers(
        dest="apps_cmd", required=True
    )
    sp = apps.add_parser("catalog", help="browse the template catalog (same as `tetra templates list`)")
    sp.add_argument("--search")
    sp.add_argument("--category")
    sp.set_defaults(func=cmd_apps_catalog)
    sp = apps.add_parser("search", help="look through the marketplace")
    sp.add_argument("words", nargs="*", help="what it's called or what it does; all apps without them")
    sp.add_argument("--category", help="such as Websites")
    sp.set_defaults(func=cmd_apps_search)
    sp = apps.add_parser("popular", help="apps to host yourself that are popular on GitHub")
    sp.add_argument("list", nargs="?", choices=["today", "top"], default="today", help="of the last day, or the 100 with the most stars")
    which = sp.add_mutually_exclusive_group()
    which.add_argument("--hide", metavar="OWNER/NAME", help="hide one for everybody (platform admins)")
    which.add_argument("--unhide", metavar="OWNER/NAME", help="show it again (platform admins)")
    sp.set_defaults(func=cmd_apps_popular)
    sp = apps.add_parser("show", help="what an app of the marketplace is made of, and what to install")
    sp.add_argument("app", help="its id from `tetra apps search`, such as wordpress")
    sp.set_defaults(func=cmd_apps_show)
    apps.add_parser("list", help="list installed apps").set_defaults(func=cmd_apps_list)
    sp = apps.add_parser("install", help="add a template as a service (same as `tetra templates install`)")
    sp.add_argument("slug")
    sp.add_argument("--name")
    sp.add_argument("--domain")
    panel.add_placement_args(sp)
    sp.add_argument("--new-project", metavar="NAME", help="make a project of this name for it")
    sp.set_defaults(func=cmd_apps_install)
    sp = apps.add_parser("start", help="start an installed app")
    sp.add_argument("project")
    sp.set_defaults(func=cmd_apps_start)
    sp = apps.add_parser("stop", help="stop an installed app")
    sp.add_argument("project")
    sp.set_defaults(func=cmd_apps_stop)
    sp = apps.add_parser("restart", help="restart an installed app's containers")
    sp.add_argument("project")
    sp.set_defaults(func=cmd_apps_restart)
    sp = apps.add_parser("volumes", help="list an app's volumes, or change those of an app from Git")
    sp.add_argument("project")
    sp.add_argument("action", nargs="?", choices=["add", "move", "detach", "attach", "delete"])
    sp.add_argument("name", nargs="?", help="the volume, such as uploads")
    sp.add_argument("path", nargs="?", help="for add and move: the folder in the app, such as /app/uploads")
    sp.add_argument("--yes", action="store_true", help="delete without typing the name")
    sp.set_defaults(func=cmd_apps_volumes)
    sp = apps.add_parser("rm", help="remove an installed app")
    sp.add_argument("project")
    sp.add_argument("--volumes", action="store_true", help="also delete volumes (data loss)")
    sp.set_defaults(func=cmd_apps_rm)
    sp = apps.add_parser("logs", help="show an app's logs")
    sp.add_argument("project")
    sp.add_argument("--lines", type=int, help="how many of the newest lines of each container (200, at most 5000)")
    sp.add_argument("--period", choices=("15m", "1h", "24h"), help="leave out what is older")
    sp.add_argument("--times", action="store_true", help="show when each line was written")
    sp.set_defaults(func=cmd_apps_logs)

    sp = apps.add_parser("compute", help="live CPU/mem/net stats for an app")
    sp.add_argument("project")
    sp.set_defaults(func=cmd_apps_compute)

    previews = commands.add_parser(
        "previews", help="per-branch preview environments"
    ).add_subparsers(dest="previews_cmd", required=True)
    sp = previews.add_parser("list", help="list preview environments")
    sp.add_argument("--project", default=None)
    sp.set_defaults(func=cmd_previews_list)
    sp = previews.add_parser("rm", help="tear down a preview environment")
    sp.add_argument("preview_id")
    sp.set_defaults(func=cmd_previews_rm)

    jobs = commands.add_parser(
        "jobs", help="scheduled jobs — cron-triggered HTTP calls"
    ).add_subparsers(dest="jobs_cmd", required=True)
    sp = jobs.add_parser("list", help="list scheduled jobs")
    sp.add_argument("--project", default="", help=panel.PROJECT_FILTER_HELP)
    sp.set_defaults(func=cmd_jobs_list)
    sp = jobs.add_parser("create", help="create a scheduled job")
    sp.add_argument("name")
    sp.add_argument("cron", help="5-field cron in UTC, e.g. '*/5 * * * *'")
    sp.add_argument("url")
    sp.add_argument("--method", default="GET", help="GET|POST|HEAD")
    sp.add_argument("--project", default="", help="the project it belongs to, by its address")
    sp.set_defaults(func=cmd_jobs_create)
    sp = jobs.add_parser("move", help="put a job of no project into a project")
    sp.add_argument("job_id")
    sp.add_argument("--project", required=True, help="the project, by its address")
    sp.set_defaults(func=cmd_jobs_move)
    sp = jobs.add_parser("rm", help="delete a scheduled job")
    sp.add_argument("job_id")
    sp.set_defaults(func=cmd_jobs_rm)
