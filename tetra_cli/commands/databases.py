"""Managed databases."""

import argparse
from typing import Any

from tetra_cli import panel
from tetra_cli.client import TetraError
from tetra_cli.output import c, die, print_table, size_text, status_color


def _db_id(client, ref: str) -> str:
    """Accept a database name or id."""
    for db in client.databases():
        if ref in (db["id"], db["name"]):
            return db["id"]
    raise TetraError(f"no database named {ref}")


def cmd_db_engines(args: argparse.Namespace) -> int:
    rows = [
        [e["key"], e["label"], ", ".join(e["versions"]), "yes" if e["supports_backup"] else "no"]
        for e in panel.client().db_engines()
    ]
    print_table(["ENGINE", "NAME", "VERSIONS", "BACKUPS"], rows)
    return 0


def cmd_db_list(args: argparse.Namespace) -> int:
    rows = [
        [d["name"], f"{d['engine_label']} {d['version']}", status_color(d.get("status", "unknown")),
         f"{d['host']}:{d['port']}", d["backup_cron"] or "off"]
        for d in panel.client().databases()
    ]
    print_table(["NAME", "ENGINE", "STATUS", "HOST", "BACKUPS"], rows)
    return 0


def cmd_db_create(args: argparse.Namespace) -> int:
    client = panel.client()
    d = client.db_create(
        args.name, args.engine, args.version, environment_id=panel.placement(client, args)
    )
    print(c("✓", "32") + f" created {d['name']} ({d['engine_label']} {d['version']})")
    print(c(f"  reachable from your apps at {d['host']}:{d['port']}", "90"))
    print(c(f"  tetra db link {d['name']} <app>   puts DATABASE_URL on an app", "90"))
    return 0


def print_database(d: dict[str, Any]) -> None:
    for key, value in [
        ("name", d["name"]), ("engine", f"{d['engine_label']} {d['version']}"),
        ("status", status_color(d["status"])), ("host", f"{d['host']}:{d['port']}"),
        ("backups", f"{d['backup_cron'] or 'off'} (keep {d['backup_keep']})"), ("id", d["id"]),
    ]:
        print(f"{key:<8} {value}")


def cmd_db_show(args: argparse.Namespace) -> int:
    client = panel.client()
    print_database(client.db_get(_db_id(client, args.database)))
    return 0


def cmd_db_connection(args: argparse.Namespace) -> int:
    client = panel.client()
    conn = client.db_connection(_db_id(client, args.database))
    print(conn["url"])
    return 0


def cmd_db_link(args: argparse.Namespace) -> int:
    client = panel.client()
    result = client.db_link(_db_id(client, args.database), args.app, args.key)
    print(c("✓", "32") + f" {result.get('message', 'linked')}")
    return 0


def cmd_db_control(args: argparse.Namespace) -> int:
    client = panel.client()
    result = client.db_control(_db_id(client, args.database), args.db_action)
    print(c("✓", "32") + f" {result.get('message', args.db_action)}")
    return 0


def cmd_db_rm(args: argparse.Namespace) -> int:
    if not args.yes:
        print(f"Refusing to delete {args.database} without --yes (removes its data and backups).")
        return 1
    client = panel.client()
    client.db_rm(_db_id(client, args.database))
    print(c("✓", "32") + f" removed {args.database}, its data and its backups")
    return 0


def cmd_db_backups(args: argparse.Namespace) -> int:
    client = panel.client()
    rows = []
    for b in client.db_backups(_db_id(client, args.database)):
        restore = b["restore_status"] and f"restore {b['restore_status']}"
        rows.append([b["id"][:8], b["created_at"][:16].replace("T", " "), b["trigger"],
                     status_color(b["status"]), size_text(b["size_bytes"]), restore or b["error"][:40]])
    print_table(["ID", "CREATED (UTC)", "TRIGGER", "STATUS", "SIZE", "NOTE"], rows)
    return 0


def _backup_id(client, database_id: str, ref: str) -> str:
    return panel.only_id(client.db_backups(database_id), ref, "backup")


def cmd_db_backup(args: argparse.Namespace) -> int:
    client = panel.client()
    b = client.db_backup(_db_id(client, args.database))
    print(c("✓", "32") + f" backup {b['id'][:8]} started; check it with: tetra db backups {args.database}")
    return 0


def cmd_db_restore(args: argparse.Namespace) -> int:
    if not args.yes:
        print(f"Refusing to restore without --yes (replaces the current data in {args.database}).")
        return 1
    client = panel.client()
    database_id = _db_id(client, args.database)
    client.db_restore(database_id, _backup_id(client, database_id, args.backup))
    print(c("✓", "32") + f" restore started; check it with: tetra db backups {args.database}")
    return 0


def cmd_db_backup_rm(args: argparse.Namespace) -> int:
    client = panel.client()
    database_id = _db_id(client, args.database)
    client.db_backup_rm(database_id, _backup_id(client, database_id, args.backup))
    print(c("✓", "32") + " backup deleted")
    return 0


def cmd_db_schedule(args: argparse.Namespace) -> int:
    client = panel.client()
    if "/" in args.database:
        # A database name has no slash: this is <project>/<environment>.
        if args.cron or args.keep is not None or args.off:
            return die("For an environment, use --time and --days.")
        env_id = panel.find_environment(client, args.database, getattr(args, "team", None))
        s = client.db_schedule(env_id, time=args.time, days=args.days)
        names = ", ".join(d["name"] for d in s.get("databases", [])) or "no databases yet"
        print(c("✓", "32") + f" backups at {s['time']} UTC, kept {s['days']} days ({names})")
        return 0
    if args.time or args.days is not None:
        return die("--time and --days are for <project>/<environment>; a database takes --cron and --keep.")
    cron = "" if args.off else args.cron
    d = client.db_update(_db_id(client, args.database), cron=cron, keep=args.keep)
    print(c("✓", "32") + f" backups: {d['backup_cron'] or 'off'} (keep {d['backup_keep']})")
    return 0


def add_to(commands: Any) -> None:
    db = commands.add_parser("db", help="managed databases and backups").add_subparsers(
        dest="db_cmd", required=True
    )
    db.add_parser("list", help="list databases").set_defaults(func=cmd_db_list)
    db.add_parser("engines", help="engines and versions on offer").set_defaults(func=cmd_db_engines)
    sp = db.add_parser("create", help="create a database (postgres, mysql, mariadb, redis)")
    sp.add_argument("name")
    sp.add_argument("--engine", default="postgres")
    sp.add_argument("--version")
    panel.add_placement_args(sp)
    sp.set_defaults(func=cmd_db_create)
    sp = db.add_parser("show", help="show a database")
    sp.add_argument("database", help="name or id")
    sp.set_defaults(func=cmd_db_show)
    sp = db.add_parser("connection", help="print the connection URL (contains the password)")
    sp.add_argument("database")
    sp.set_defaults(func=cmd_db_connection)
    sp = db.add_parser(
        "link", help="point an app env var at this database (${{name.url}}, same environment)"
    )
    sp.add_argument("database")
    sp.add_argument("app", help="app project")
    sp.add_argument("--key", default="DATABASE_URL")
    sp.set_defaults(func=cmd_db_link)
    for action in ("start", "stop", "restart"):
        sp = db.add_parser(action, help=f"{action} a database")
        sp.add_argument("database")
        sp.set_defaults(func=cmd_db_control, db_action=action)
    sp = db.add_parser("rm", help="delete a database, its data and its backups")
    sp.add_argument("database")
    sp.add_argument("--yes", action="store_true")
    sp.set_defaults(func=cmd_db_rm)
    sp = db.add_parser("backups", help="list backups")
    sp.add_argument("database")
    sp.set_defaults(func=cmd_db_backups)
    sp = db.add_parser("backup", help="back up now")
    sp.add_argument("database")
    sp.set_defaults(func=cmd_db_backup)
    sp = db.add_parser("restore", help="replace the data with a backup")
    sp.add_argument("database")
    sp.add_argument("backup", help="backup id (a prefix is enough)")
    sp.add_argument("--yes", action="store_true")
    sp.set_defaults(func=cmd_db_restore)
    sp = db.add_parser("backup-rm", help="delete a backup")
    sp.add_argument("database")
    sp.add_argument("backup")
    sp.set_defaults(func=cmd_db_backup_rm)
    sp = db.add_parser(
        "schedule",
        help="backup schedule: of <project>/<env> (--time, --days), or of one database (--cron, --keep)",
    )
    sp.add_argument("database", help="a database, or <project>/<environment> for all of its databases")
    sp.add_argument("--cron")
    sp.add_argument("--keep", type=int)
    sp.add_argument("--off", action="store_true", help="turn scheduled backups off")
    sp.add_argument("--time", help="HH:MM, UTC, for every database of the environment")
    sp.add_argument("--days", type=int, help="keep backups this many days (1 to 90)")
    sp.add_argument("--team")
    sp.set_defaults(func=cmd_db_schedule)
