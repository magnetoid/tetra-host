"""Backups of apps, databases and the mail server."""

import argparse
import sys
from typing import Any

from tetra_cli import panel
from tetra_cli.output import c, die, print_table, size_text, status_color, utc_minute


def _off_server(b: dict) -> str:
    """Where the copy off the server is, in a word or two."""
    if b["away"]:
        return "yes"
    return {"error": "failed, trying again", "waiting": "waiting", "running": "copying"}.get(
        b["away_status"], "no"
    )


def cmd_backup_list(args: argparse.Namespace) -> int:
    client = panel.client()
    env_id = panel.find_environment(client, args.project, args.team)
    rows = client.backup_history(env_id) if args.all else [
        item["last"] or {**item, "app": app["app"], "id": "", "created_at": None}
        for app in client.backups(env_id)["apps"] for item in app["items"]
    ]
    print_table(
        ["ID", "APP", "WHAT", "MADE (UTC)", "STATUS", "SIZE", "HERE", "OFF THE SERVER", "NOTE"],
        [
            [
                b["id"][:8], b["app"], b["label"], utc_minute(b["created_at"]),
                *([status_color(b["status"]), size_text(b["size_bytes"]), "yes" if b["here"] else "no",
                   _off_server(b),
                   b["error"] or b["restore_error"] or b["away_error"] or b["note"]
                   or ("Check this: much smaller than before" if b["suspicious"] else "")]
                  if b["id"] else ["not backed up yet", "", "", "", ""]),
            ]
            for b in rows
        ],
    )
    return 0


def cmd_backup_now(args: argparse.Namespace) -> int:
    client = panel.client()
    started = client.back_up_now(panel.find_environment(client, args.project, args.team), args.days)
    print(c("✓", "32") + f" {len(started)} backups started; see them with: tetra backup list {args.project}")
    return 0


def cmd_backup_restore(args: argparse.Namespace) -> int:
    client = panel.client()
    env_id = panel.find_environment(client, args.project, args.team)
    found = [b for b in client.backup_history(env_id) if b["id"].startswith(args.backup)]
    if len(found) != 1:
        return die(f"{'no' if not found else 'more than one'} backup {args.backup}")
    backup = found[0]
    app = backup["app"]
    print(
        f"This puts back {backup['label']} of {app} as it was {utc_minute(backup['created_at'])} UTC.\n"
        "The app is offline meanwhile. What is there now is backed up first."
    )
    name = args.app
    if not name:
        if args.yes or not sys.stdin.isatty():
            return die(f"say which app is replaced: --app {app}")
        name = input("Type the app's name to go on: ").strip()
    if name != app:
        return die("that isn't the app's name, so nothing was changed")
    if args.app and not args.yes:
        if not sys.stdin.isatty():
            return die("add --yes to restore without a question")
        if input("Restore it? [y/N] ").strip().lower() not in {"y", "yes"}:
            return die("nothing was changed")
    client.backup_restore(backup["id"], name)
    print(c("✓", "32") + f" restore started; check it with: tetra backup list {args.project} --all")
    return 0


def cmd_backup_schedule(args: argparse.Namespace) -> int:
    client = panel.client()
    env_id = panel.find_environment(client, args.project, args.team)
    plan = client.backups(env_id)["plan"]
    changes = {
        k: v for k, v in (
            ("time", args.time), ("days_here", args.days_here), ("days_away", args.days_away)
        ) if v is not None
    }
    paused = [a for a in plan["paused_apps"] if a not in (args.no_pause or [])]
    paused += [a for a in args.pause or [] if a not in paused]
    if changes or paused != plan["paused_apps"]:
        plan = client.backup_plan(env_id, {**plan, **changes, "paused_apps": paused})
    print(
        f"every day at {plan['time']} UTC, kept {plan['days_here']} days on the server and "
        f"{plan['days_away']} days off it"
    )
    if plan["paused_apps"]:
        print("paused while files are copied: " + ", ".join(plan["paused_apps"]))
    return 0


def _mail_server(mail: dict) -> str:
    good = next((b for b in mail["backups"] if b["status"] == "ok"), None)
    before = f"the last good one {utc_minute(good['created_at'])} UTC" if good else ""
    if mail["found"] is False:
        gone = "Mailcow isn't on this server, so the panel doesn't back up its mail"
        return ", ".join(part for part in (gone, before) if part)
    last = mail["backups"][0] if mail["backups"] else None
    said = [
        f"{last['status']}, {utc_minute(last['created_at'])} UTC, off the server: {_off_server(last)}"
        if last else "not backed up yet",
        "once a day" if mail["every_hours"] == 24 else f"every {mail['every_hours']} hours",
        last["error"] if last else "", before if last and last["status"] == "error" else "", mail["problem"],
    ]
    return ", ".join(part for part in said if part)


def cmd_backup_mail(args: argparse.Namespace) -> int:
    client = panel.client()
    if args.every is None and not args.now:
        print(_mail_server(client.backup_status()["mail"]))
        return 0
    if args.every is not None:
        print(c("✓", "32") + f" saved: {_mail_server(client.mail_backup_schedule(args.every))}")
    if args.now:
        client.back_up_mail()
        print(c("✓", "32") + " the backup of the mail server has started; see it with: tetra backup mail")
    return 0


def cmd_backup_status(args: argparse.Namespace) -> int:
    s = panel.client().backup_status()
    storage = s["storage"]
    print(f"Recovery key  {'confirmed' if s['recovery_key_confirmed_at'] else 'not confirmed yet'}")
    if storage["connected"]:
        state = "protected" if storage["protected"] else "not protected"
        print(f"Storage       {storage['bucket']}, {state}. {storage['problem']}".rstrip())
    else:
        print("Storage       not connected: nothing is kept off the server")
    own = s["panel"][0] if s["panel"] else None
    print("The panel     " + (
        f"{own['status']}, {utc_minute(own['created_at'])} UTC, off the server: {_off_server(own)}"
        if own else "not backed up yet"
    ))
    print("The mail      " + _mail_server(s["mail"]))
    print(f"Free space    {size_text(s['free_bytes'])}\n")
    print_table(
        ["TEAM", "LAST GOOD (UTC)", "FAILED", "NO COPY OFF THE SERVER", "HERE", "OFF THE SERVER"],
        [[t["team"], utc_minute(t["last_at"]), str(t["failed"]), str(t["late"]),
          size_text(t["here_bytes"]), size_text(t["away_bytes"])] for t in s["teams"]],
    )
    return 0


def add_to(commands: Any) -> None:
    backup = commands.add_parser(
        "backup", help="backups of apps: their files and databases, on the server and off it"
    ).add_subparsers(dest="backup_cmd", required=True)

    def of_project(name: str, func: Any, about: str) -> argparse.ArgumentParser:
        sp = backup.add_parser(name, help=about)
        sp.add_argument("project", help="<project> or <project>/<environment>")
        sp.add_argument("--team")
        sp.set_defaults(func=func)
        return sp

    sp = of_project("list", cmd_backup_list, "the last backup of each thing")
    sp.add_argument("--all", action="store_true", help="every backup, the newest first")
    sp = of_project("now", cmd_backup_now, "back up now")
    sp.add_argument("--days", type=int, help="keep it off the server this many days (7 to 365)")
    sp = of_project("restore", cmd_backup_restore, "put a backup back; the present state is kept first")
    sp.add_argument("backup", help="backup id (a prefix is enough)")
    sp.add_argument("--app", help="the name of the app that is replaced")
    sp.add_argument("--yes", action="store_true", help="don't ask; --app is still needed")
    sp = of_project("schedule", cmd_backup_schedule, "see or change when backups are made and kept")
    sp.add_argument("--time", help="HH:MM, UTC")
    sp.add_argument("--days-here", type=int, help="1 to 7")
    sp.add_argument("--days-away", type=int, help="7 to 90")
    sp.add_argument("--pause", action="append", metavar="APP", help="pause it while its files are copied")
    sp.add_argument("--no-pause", action="append", metavar="APP")
    sp = backup.add_parser("mail", help="the whole mail server's backup (platform admins)")
    sp.add_argument("--now", action="store_true", help="back it up now")
    sp.add_argument("--every", type=int, choices=[6, 24], metavar="HOURS", help="6 or 24")
    sp.set_defaults(func=cmd_backup_mail)
    backup.add_parser(
        "status", help="all teams, the storage and the panel's own backup (platform admins)"
    ).set_defaults(func=cmd_backup_status)
