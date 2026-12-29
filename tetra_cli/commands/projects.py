"""Projects, their environments and services."""

import argparse
from typing import Any

from tetra_cli import panel
from tetra_cli.client import TetraClient, TetraError
from tetra_cli.commands.databases import print_database
from tetra_cli.output import c, print_table
from tetra_cli.service_words import how_it_is, part_word, problem_lines


def _app_rows(apps: list[dict], with_team: bool = False) -> list[list[str]]:
    rows = []
    for a in apps:
        row = [a.get("id", "")[:8], a.get("name", ""), a.get("kind") or a.get("driver", ""),
               f"{a['project']['slug']}/{a['environment']['slug']}", a.get("domain", "") or "—"]
        rows.append(([a["team"]["slug"]] if with_team else []) + row)
    return rows


def _service(client: TetraClient, project: str, env: str, name: str, team: str | None) -> tuple[str, str, str]:
    """A service of the environment by the name the console shows: ``(id, name, kind)``."""
    for row in client.team_apps(panel.default_team(client, team), project, env):
        if row.get("kind") == "database" and row.get("database_id"):
            db_name = client.db_get(row["database_id"])["name"]
            if name in (db_name, row["database_id"]):
                return row["id"], db_name, "database"
        elif name in (row.get("external_id"), row.get("name")):
            return row["id"], row.get("external_id") or row["name"], "app"
    raise TetraError(f"No service '{name}' in {project}/{env}.")


def cmd_project_move(args: argparse.Namespace) -> int:
    client = panel.client()
    service_id, name, _ = _service(client, args.project, args.env, args.service, args.team)
    client.move_service(args.project, service_id, panel.find_environment(client, args.to, args.team), env=args.env)
    print(c("✓", "32") + f" {name} moved to {args.to}")
    return 0


def cmd_project_mail(args: argparse.Namespace) -> int:
    client = panel.client()
    if args.add:
        client.move_mail_domain(args.project, args.add)
        print(c("✓", "32") + f" the mail of {args.add} is now in {args.project}")
        return 0
    if args.remove:
        client.let_mail_domain_go(args.project, args.remove)
        print(c("✓", "32") + f" the mail of {args.remove} is no longer in {args.project}; its mailboxes stay")
        return 0
    mail = client.project_mail(args.project)
    for title, domains in (("In this project", mail["domains"]), ("In no project", mail["unlinked"])):
        if domains:
            print(c(title, "1"))
            for d in domains:
                print(f"  {d['name']}  {d['mailboxes']} mailboxes, {d['aliases']} aliases")
    if mail["canSetUp"]:
        print(c("Mail can be set up on", "1"))
        for name in mail["canSetUp"]:
            print(f"  {name}  tetra mail domain add {name} --project {args.project}")
    if not any(mail.values()):
        print("No mail in this project, and no domain to set it up on yet.")
    return 0


_KEPT = {"cloudflare": "at Cloudflare, managed here", "elsewhere": "kept elsewhere", "unknown": "can't tell now"}


def cmd_project_dns(args: argparse.Namespace) -> int:
    client = panel.client()
    if args.add:
        client.move_dns_domain(args.project, args.add)
        print(c("✓", "32") + f" {args.add} is now in {args.project}")
        return 0
    if args.remove:
        client.let_dns_domain_go(args.project, args.remove)
        print(c("✓", "32") + f" {args.remove} is no longer in {args.project}; its records stay")
        return 0
    dns = client.project_dns(args.project, args.domain)
    for domain in dns["domains"]:
        print(f"{c(domain['name'], '1')}  {_KEPT[domain['kept']]}")
    place = dns["open"]
    if place:
        now = place["nameServersNow"]
        print(f"\nName servers of {place['name']} now: " + ("no answer" if now is None else ", ".join(now) or "none"))
        if place["kept"] == "cloudflare" and not place["active"]:
            print("Set these where the domain was bought: " + ", ".join(place["nameServers"]))
    if dns["unlinked"]:
        print("\nIn no project: " + ", ".join(dns["unlinked"]))
    if not dns["domains"] and not dns["unlinked"]:
        print("No domain in this project yet.")
    return 0


def cmd_project_storage(args: argparse.Namespace) -> int:
    storage = panel.client().project_storage(args.project)
    for title, buckets in (("In this project", storage["buckets"]), ("In no project", storage["unlinked"])):
        if buckets:
            print(c(title, "1"))
            for bucket in buckets:
                print(f"  {bucket['label']}  {bucket['name']}  {bucket['endpoint']}")
    if not storage["buckets"] and not storage["unlinked"]:
        print("No buckets yet." if storage["configured"] else "File storage isn't set up on this platform yet.")
    return 0


def _parts_of(project: dict[str, Any], client: TetraClient, slug: str) -> list[tuple[str, Any]]:
    """Mail, DNS and storage belong to a project as a whole, so they show with its production."""
    if project["environment"]["kind"] != "production":
        return []
    return [
        ("Mail", lambda: [
            (d["name"], "on" if d["active"] else "off", f"{d['mailboxes']} mailboxes, {d['aliases']} aliases")
            for d in client.project_mail(slug)["domains"]
        ]),
        ("DNS", lambda: [(d["name"], _KEPT[d["kept"]], "") for d in client.project_dns(slug)["domains"]]),
        ("File storage", lambda: [(b["label"], "", b["name"]) for b in client.project_storage(slug)["buckets"]]),
    ]


def cmd_project_show(args: argparse.Namespace) -> int:
    """All the services of a project, as its Overview in the panel lists them."""
    client = panel.client()
    project = client.console_project(args.project, args.env)
    print(f"{c(project['name'], '1')}  {project['environment']['name']}")

    def group(title: str, rows: list[tuple[str, str, str]], wrong: dict[str, list[str]] | None = None) -> None:
        if rows:
            print("\n" + c(title, "1"))
        for row in rows:
            print("  " + "  ".join(part for part in row if part))
            for line in (wrong or {}).get(row[0], []):
                print("    " + c(line, "31"))

    for title, kind in (("Apps", "app"), ("Databases", "database")):
        here = [s for s in project["services"] if s["kind"] == kind]
        group(title, [
            (s["name"], how_it_is(s), ", ".join(filter(None, (s["detail"], s["address"])))) for s in here
        ], {s["name"]: problem_lines(s) for s in here})
    if not project["services"]:
        print("\nNo apps or databases here yet.")
    group("Removed, data kept", [
        (k["name"], f"removed {k['removedAt'][:10]}", "") for k in project.get("keptData", [])
    ])
    for title, read in _parts_of(project, client, args.project):
        try:
            group(title, read())
        except TetraError as exc:
            # 404: its plugin is off.
            if exc.status != 404:
                print(f"\n{c(title, '1')}\n  can't be read right now")
    return 0


def cmd_project_service(args: argparse.Namespace) -> int:
    """What the Overview of one app says, or `tetra db show` for a database."""
    client = panel.client()
    services = client.console_project(args.project, args.env)["services"]
    found = next((s for s in services if s["name"] == args.name), None)
    if found is None:
        raise TetraError(f"No service '{args.name}' in {args.project}/{args.env}.")
    if found["kind"] == "database":
        print_database(client.db_get(found["ref"]))
        for line in problem_lines(found, all_of_them=True):
            print(c(line, "31"))
        return 0
    app = client.console_app(args.project, found["ref"], args.env)
    service, live = app["service"], app["live"]
    print(f"{c(service['name'], '1')}  {how_it_is(service)}")
    print("  " + ", ".join(filter(None, (service["detail"], service["address"]))))
    for line in problem_lines(service):
        print("  " + c(line, "31"))
    if live is None:
        print("  Live: nothing yet")
    else:
        version = ", ".join(filter(None, (live["commit"][:7], live["branch"])))
        name = f"{live['message']} ({version})" if live["message"] and version else live["message"] or version
        since = f"since {live['liveAt'][:16].replace('T', ' ')} UTC"
        print("  Live: " + ", ".join(filter(None, (name, since, live["author"] and f"by {live['author']}"))))
    if service["deploying"]:
        print("  A new version is being deployed.")
    if app["parts"]:
        print("\n" + c("Parts", "1"))
    for part in app["parts"]:
        print("  " + "  ".join(filter(None, (part["name"], part_word(part["state"]), part["image"]))))
    if app["partsNote"]:
        print(f"  {app['partsNote']}")
    return 0


def cmd_project_map(args: argparse.Namespace) -> int:
    """What the map on a project's Overview shows, in words."""
    found = panel.client().project_map(args.project, args.env)
    names = {s["id"]: s["name"] for s in found["services"]}
    for service in found["services"]:
        what = "app" if service["kind"] == "app" else service["detail"]
        print(f"{c(service['name'], '1')}  {what}, {how_it_is(service)}")
        # A panel from before only has them on the map.
        wrong = problem_lines(service) if "problems" in service else [
            p["what"] for p in found["problems"] if p["service"] == service["id"]
        ]
        for line in wrong:
            print(f"    problem: {line}")
        for data in found["data"]:
            if data["service"] == service["id"]:
                print(f"    data: {', '.join(data['names'])}")
        for arrow in found["arrows"]:
            if arrow["source"] == service["id"] and arrow["target"] in names:
                print(f"    uses {names[arrow['target']]} ({', '.join(arrow['variables'])})")
    if not found["services"]:
        print("No apps or databases here yet.")
    if found["dataNote"]:
        print(found["dataNote"])
    return 0


def cmd_project_security(args: argparse.Namespace) -> int:
    marks = {"fix": c("✗", "31"), "ok": c("✓", "32"), "unknown": c("?", "33")}
    for check in panel.client().project_security(args.project)["checks"]:
        print(f"{marks[check['state']]} {c(check['title'], '1')}\n    {check['text']}")
        for found in check["found"]:
            print(f"    - {found['name']} {found['detail']}".rstrip())
    return 0


def cmd_project_rm_service(args: argparse.Namespace) -> int:
    client = panel.client()
    service_id, name, kind = _service(client, args.project, args.env, args.service, args.team)
    if not args.yes:
        what = "the app, its data and its backups on the server."
        if kind == "database":
            what = "the database, its data and its backups."
        elif not args.data:
            what = (
                "the app. Any data it has stays on the server and keeps the name taken, "
                f"until `tetra project delete-data {args.project} {name}`."
            )
        print(f"Refusing to remove {name} without --yes. This removes {what}")
        return 1
    client.remove_service(args.project, service_id, name, env=args.env, data=args.data)
    print(c("✓", "32") + f" {name} removed")
    return 0


def cmd_project_delete_data(args: argparse.Namespace) -> int:
    if not args.yes:
        print(
            f"Refusing to delete the data of {args.name} without --yes. Its backups on the server go too. "
            "This can't be undone."
        )
        return 1
    client = panel.client()
    kept = client.console_project(args.project, args.env)["keptData"]
    found = next((k for k in kept if k["name"] == args.name), None)
    if found is None:
        raise TetraError(f"No data of a removed app called {args.name} is kept here.")
    client.delete_kept_data(args.project, found["id"], args.name)
    print(c("✓", "32") + f" the data of {args.name} is deleted")
    return 0


def cmd_projects_list(args: argparse.Namespace) -> int:
    client = panel.client()
    team = panel.default_team(client, args.team)
    rows = [[p["slug"], p["name"], str(p["environments"]), str(p["apps"])]
            for p in client.team_projects(team)]
    print_table(["SLUG", "NAME", "ENVS", "APPS"], rows)
    return 0


def cmd_projects_create(args: argparse.Namespace) -> int:
    client = panel.client()
    p = client.create_team_project(panel.default_team(client, args.team), args.name, args.slug)
    print(c("✓", "32") + f" project {p['slug']} created (with a production environment)")
    return 0


def cmd_projects_rename(args: argparse.Namespace) -> int:
    client = panel.client()
    client.rename_team_project(panel.default_team(client, args.team), args.project, args.name)
    print(c("✓", "32") + f" project {args.project} renamed to {args.name}")
    return 0


def cmd_projects_delete(args: argparse.Namespace) -> int:
    if not args.yes:
        print(f"Refusing to delete project {args.project} without --yes.")
        return 1
    client = panel.client()
    client.delete_team_project(panel.default_team(client, args.team), args.project)
    print(c("✓", "32") + f" project {args.project} deleted")
    return 0


def cmd_envs_list(args: argparse.Namespace) -> int:
    client = panel.client()
    envs = client.environments(panel.default_team(client, args.team), args.project)
    print_table(["SLUG", "NAME", "KIND", "APPS", "ID"],
                [[e["slug"], e["name"], e["kind"], str(e["apps"]), e["id"]] for e in envs])
    return 0


def cmd_envs_create(args: argparse.Namespace) -> int:
    client = panel.client()
    e = client.create_environment(
        panel.default_team(client, args.team), args.project, args.name, args.kind, args.slug
    )
    print(c("✓", "32") + f" environment {e['slug']} ({e['kind']}) created  id={e['id']}")
    return 0


def cmd_envs_delete(args: argparse.Namespace) -> int:
    if not args.yes:
        print(f"Refusing to delete environment {args.environment} without --yes.")
        return 1
    client = panel.client()
    client.delete_environment(panel.default_team(client, args.team), args.project, args.environment)
    print(c("✓", "32") + f" environment {args.environment} deleted")
    return 0


def cmd_workspace_apps(args: argparse.Namespace) -> int:
    client = panel.client()
    headers = ["ID", "NAME", "KIND", "PROJECT/ENV", "DOMAIN"]
    if args.all:
        print_table(["TEAM", *headers], _app_rows(client.platform_apps(), with_team=True))
        return 0
    apps = client.team_apps(panel.default_team(client, args.team), args.project, args.environment)
    print_table(headers, _app_rows(apps))
    return 0


def cmd_workspace_move(args: argparse.Namespace) -> int:
    client = panel.client()
    team = panel.default_team(client, args.team)
    app_id = panel.whole_id(args.app_id, "service", lambda: client.team_apps(team))
    a = client.move_app(team, app_id, args.environment_id)
    print(c("✓", "32") + f" {a['name']} is now in {a['project']['slug']}/{a['environment']['slug']}")
    return 0


def add_to(commands: Any) -> None:
    projects = commands.add_parser(
        "project", help="team projects in the hierarchy"
    ).add_subparsers(dest="project_cmd", required=True)
    sp = projects.add_parser("list", help="list a team's projects")
    sp.add_argument("--team")
    sp.set_defaults(func=cmd_projects_list)
    sp = projects.add_parser("create", help="create a project (gets a production environment)")
    sp.add_argument("name")
    sp.add_argument("--slug")
    sp.add_argument("--team")
    sp.set_defaults(func=cmd_projects_create)
    sp = projects.add_parser("rename", help="rename a project")
    sp.add_argument("project")
    sp.add_argument("name")
    sp.add_argument("--team")
    sp.set_defaults(func=cmd_projects_rename)
    sp = projects.add_parser("delete", help="delete an empty project")
    sp.add_argument("project")
    sp.add_argument("--team")
    sp.add_argument("--yes", action="store_true")
    sp.set_defaults(func=cmd_projects_delete)
    sp = projects.add_parser(
        "move", help="move a service to another environment or project (refused while a ${{…}} variable ties it)"
    )
    sp.add_argument("project")
    sp.add_argument("service", help="its name, as the console shows it")
    sp.add_argument("--to", required=True, help="<project>/<environment>, or <project> for its production")
    sp.add_argument("--env", default="production", help="the environment it is in now")
    sp.add_argument("--team")
    sp.set_defaults(func=cmd_project_move)
    sp = projects.add_parser("show", help="all the services of a project: apps, databases, mail, DNS and storage")
    sp.add_argument("project", help="its slug")
    sp.add_argument("--env", default="production", help="environment slug (default: production)")
    sp.set_defaults(func=cmd_project_show)
    sp = projects.add_parser("service", help="how one service of a project is doing, and what it is made of")
    sp.add_argument("project", help="its slug")
    sp.add_argument("name", help="the service, as `tetra project show` lists it")
    sp.add_argument("--env", default="production", help="environment slug (default: production)")
    sp.set_defaults(func=cmd_project_service)
    sp = projects.add_parser("mail", help="a project's mail domains, or bring one in and take one out")
    sp.add_argument("project", help="its slug")
    which = sp.add_mutually_exclusive_group()
    which.add_argument("--add", metavar="DOMAIN", help="bring in a mail domain of no project")
    which.add_argument("--remove", metavar="DOMAIN", help="take one out; its mailboxes stay")
    sp.set_defaults(func=cmd_project_mail)
    sp = projects.add_parser("dns", help="a project's domains and where their DNS is kept")
    sp.add_argument("project", help="its slug")
    which = sp.add_mutually_exclusive_group()
    which.add_argument("--domain", help="which of its domains to tell more about")
    which.add_argument("--add", metavar="DOMAIN", help="bring in a domain of no project")
    which.add_argument("--remove", metavar="DOMAIN", help="take one out; its records stay")
    sp.set_defaults(func=cmd_project_dns)
    sp = projects.add_parser("storage", help="a project's file storage")
    sp.add_argument("project", help="its slug")
    sp.set_defaults(func=cmd_project_storage)
    sp = projects.add_parser("map", help="how a project's services are and what uses what")
    sp.add_argument("project", help="its slug")
    sp.add_argument("--env", default="production")
    sp.set_defaults(func=cmd_project_map)
    sp = projects.add_parser("security", help="what to put right in a project, the worst first")
    sp.add_argument("project", help="its slug")
    sp.set_defaults(func=cmd_project_security)
    sp = projects.add_parser("rm-service", help="remove one service of a project")
    sp.add_argument("project")
    sp.add_argument("service", help="its name, as the console shows it")
    sp.add_argument("--env", default="production")
    sp.add_argument("--data", action="store_true", help="also delete a template or imported app's data")
    sp.add_argument("--team")
    sp.add_argument("--yes", action="store_true")
    sp.set_defaults(func=cmd_project_rm_service)
    sp = projects.add_parser("delete-data", help="delete what a removed app left on the server")
    sp.add_argument("project", help="its slug")
    sp.add_argument("name", help="the removed app, as `tetra project show` lists it")
    sp.add_argument("--env", default="production")
    sp.add_argument("--yes", action="store_true")
    sp.set_defaults(func=cmd_project_delete_data)

    envs = commands.add_parser(
        "environment", help="project environments (`tetra deploys env` manages env vars)"
    ).add_subparsers(dest="environment_cmd", required=True)
    sp = envs.add_parser("list", help="list a project's environments")
    sp.add_argument("project")
    sp.add_argument("--team")
    sp.set_defaults(func=cmd_envs_list)
    sp = envs.add_parser("create", help="create an environment")
    sp.add_argument("project")
    sp.add_argument("name")
    sp.add_argument("--kind", choices=["production", "staging", "preview"], default="staging")
    sp.add_argument("--slug")
    sp.add_argument("--team")
    sp.set_defaults(func=cmd_envs_create)
    sp = envs.add_parser("delete", help="delete an environment with no apps")
    sp.add_argument("project")
    sp.add_argument("environment")
    sp.add_argument("--team")
    sp.add_argument("--yes", action="store_true")
    sp.set_defaults(func=cmd_envs_delete)

    sp = commands.add_parser(
        "services", help="every service (app, database, template) with its project and environment"
    )
    sp.add_argument("--team")
    sp.add_argument("--project")
    sp.add_argument("--environment")
    sp.add_argument("--all", action="store_true", help="every team's services (platform-admin)")
    sp.set_defaults(func=cmd_workspace_apps)

    workspace = commands.add_parser(
        "workspace", help="services placed in the team → project → environment hierarchy"
    ).add_subparsers(dest="workspace_cmd", required=True)
    sp = workspace.add_parser("apps", help="list services (same as `tetra services`)")
    sp.add_argument("--team")
    sp.add_argument("--project")
    sp.add_argument("--environment")
    sp.add_argument("--all", action="store_true", help="every team's apps (platform-admin)")
    sp.set_defaults(func=cmd_workspace_apps)
    sp = workspace.add_parser("move", help="move a service to another environment")
    sp.add_argument("app_id")
    sp.add_argument("environment_id")
    sp.add_argument("--team")
    sp.set_defaults(func=cmd_workspace_move)
