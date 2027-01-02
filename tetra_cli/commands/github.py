"""The team's connection with GitHub. Connecting needs a browser, so it is made in the console."""

import argparse
from typing import Any

from tetra_cli import panel
from tetra_cli.output import c, die


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def cmd_github_show(args: argparse.Namespace) -> int:
    found = panel.client().github()
    if not found["ready"]:
        print(c("GitHub isn't set up on this panel yet. A platform admin does that once, in the console.", "90"))
        return 0
    if not found["connections"]:
        print(c("not connected: open Settings, GitHub in the console", "90"))
        return 0
    for one in found["connections"]:
        paused = c("  paused at GitHub", "33") if one["suspended"] else ""
        print(f"{c(one['account'], '1;36')}  {_count(one['repositories'], 'repository', 'repositories')}{paused}")
        print(f"  connected {one['connectedAt'][:10]} by {one['connectedBy']} as {one['githubLogin']}")
        if one["leftOut"]:
            left = _count(one["leftOut"], "repository", "repositories")
            print(f"  left out: {left} that {one['githubLogin']} doesn't administer")
        if one["apps"]:
            print(f"  apps: {', '.join(one['apps'])}")
    return 0


def cmd_github_disconnect(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = args.account.lower()
    found = [one for one in client.github()["connections"] if one["account"].lower() == wanted]
    if not found:
        return die(f"{args.account} isn't connected")
    (one,) = found[:1]
    if not args.yes:
        apps = f" These can't be deployed until you connect it again: {', '.join(one['apps'])}." if one["apps"] else ""
        return die(f"this disconnects {one['account']}.{apps} Add --yes to do it.")
    client.github_disconnect(one["id"])
    print(c("✓", "32") + f" {one['account']} is disconnected. Its apps go on running.")
    return 0


def add_to(commands: Any) -> None:
    github = commands.add_parser(
        "github", help="the team's connection with GitHub"
    ).add_subparsers(dest="github_cmd", required=True)
    github.add_parser("show", help="the connected accounts and their apps").set_defaults(func=cmd_github_show)
    sp = github.add_parser("disconnect", help="end the connection with an account (owners and admins)")
    sp.add_argument("account", help="its name at GitHub")
    sp.add_argument("--yes", action="store_true", help="do it")
    sp.set_defaults(func=cmd_github_disconnect)
