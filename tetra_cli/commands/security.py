"""Security of everything: what to put right, and who attacks the apps."""

import argparse
from typing import Any

from tetra_cli import panel
from tetra_cli.output import c, print_table

WATCH = {
    "off": "Nobody watches for attacks.",
    "starting": "CrowdSec is starting.",
    "watching": "Watching only. Nobody is blocked.",
    "stopped": "Nobody watches for attacks now: CrowdSec doesn't answer.",
}
PERIODS = ["24h", "7d", "30d", "90d"]


def _target(target: dict) -> str:
    return ", ".join(part for part in (target["host"] or target["app"] or "the server", target["account"]) if part)


def _when(at: str) -> str:
    return at[:16].replace("T", " ")


def cmd_security(args: argparse.Namespace) -> int:
    client = panel.client()
    if found := client.attacks_if_watched(args.period):
        _print_attacks(found)
    to_fix = client.security()
    print(c("To put right", "1"))
    for name, checks in [("Your team", to_fix["team"]), *((p["name"], p["checks"]) for p in to_fix["projects"])]:
        for check in checks:
            print(f"  {name}: {check['title']}")
    if not to_fix["team"] and not to_fix["projects"]:
        print("  Nothing.")
    return 0


def _print_attacks(found: dict) -> None:
    print(c(WATCH[found["watch"]["state"]], "1"))
    print(f"{found['attacks']} attacks from {found['addresses']} addresses on {found['apps']} apps ({found['period']})")
    if found["targets"]:
        print_table(["AIMED AT", "ATTACKS"], [[_target(t), str(t["attacks"])] for t in found["targets"]])
        print_table(["WHAT THEY TRIED", "ATTACKS"], [[t["label"], str(t["attacks"])] for t in found["tried"]])


def cmd_attacks(args: argparse.Namespace) -> int:
    found = panel.client().attacks(project=args.project, period=args.period, search=args.search, page=args.page)
    print_table(["WHEN (UTC)", "FROM", "COUNTRY", "WHAT THEY TRIED", "AIMED AT"], [
        [_when(a["at"]), a["address"], a["country"] or "-", a["tried"], _target(a["target"])] for a in found["attacks"]
    ])
    print(f"{found['total']} attacks, page {found['page']} of {found['pages']}")
    return 0


def cmd_from(args: argparse.Namespace) -> int:
    found = panel.client().attacks_from(args.address)
    print(c(found["address"], "1") + f"  {found['country'] or 'unknown country'}  {found['total']} attacks  "
          f"{_when(found['firstAt'])} to {_when(found['lastAt'])}")
    for attack in found["attacks"]:
        print(f"{_when(attack['at'])}  {attack['tried']}  {_target(attack['target'])}")
        for asked in attack["asked"]:
            print(f"    {asked['method']} {asked['path']} {asked['status']}".rstrip())
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    client = panel.client()
    found = client.set_attack_watch(args.to == "on") if args.to else client.attack_watch()
    print(WATCH[found["state"]])
    if found["problem"]:
        print(found["problem"])
    return 0


def add_to(commands: Any) -> None:
    sp = commands.add_parser("security", help="what to put right in all projects, and attacks on your apps")
    sp.add_argument("--period", default="7d", choices=PERIODS)
    sp.set_defaults(func=cmd_security)
    parts = sp.add_subparsers(dest="security_cmd")

    part = parts.add_parser("attacks", help="each attack, the newest first")
    part.add_argument("--project", default="", metavar="SLUG")
    part.add_argument("--period", default="7d", choices=PERIODS)
    part.add_argument("--search", default="", metavar="WORDS", help="the start of an address, or part of a domain")
    part.add_argument("--page", type=int, default=1)
    part.set_defaults(func=cmd_attacks)

    part = parts.add_parser("from", help="what one address did")
    part.add_argument("address")
    part.set_defaults(func=cmd_from)

    part = parts.add_parser("watch", help="whether CrowdSec watches for attacks, or switch it (platform admins)")
    part.add_argument("to", nargs="?", choices=["on", "off"])
    part.set_defaults(func=cmd_watch)
