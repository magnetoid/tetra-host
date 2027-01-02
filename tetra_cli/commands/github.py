"""The team's connection with GitHub. Connecting needs a browser, so it is made in the console."""

import argparse
from typing import Any

from tetra_cli import panel
from tetra_cli.client import TetraClient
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


def cmd_github_repositories(args: argparse.Namespace) -> int:
    found = panel.client().github_repositories(" ".join(args.words), args.page)
    if not found["repositories"]:
        print(c("no connected repository. Connect GitHub in the console, under Settings, GitHub", "90"))
        return 0
    for one in found["repositories"]:
        kind = "private" if one["private"] else "public"
        print(f"{c(one['name'], '1;36')}  {kind}, {one['defaultBranch']}")
        if one["apps"]:
            print(f"  apps: {', '.join(one['apps'])}")
        if not one["fresh"]:
            print(c("  connect GitHub again in the console before you make an app from it", "33"))
    if found["pages"] > 1:
        print(c(f"page {found['page']} of {found['pages']}, {found['total']} in all (--page N)", "90"))
    return 0


def _repository(client: TetraClient, name: str) -> dict | None:
    """The connected one with exactly this name: a search finds others too."""
    page = pages = 1
    while page <= pages:
        found = client.github_repositories(name, page)
        for one in found["repositories"]:
            if one["name"].lower() == name.lower():
                return one
        page, pages = page + 1, found["pages"]
    return None


def cmd_github_deploy(args: argparse.Namespace) -> int:
    client = panel.client()
    found = _repository(client, args.repository)
    if found is None:
        return die(f"{args.repository} isn't among the connected repositories. See `tetra github repositories`.")
    made = client.github_make_app({
        "repositoryId": found["id"], "name": args.name or found["name"].split("/")[-1], "project": args.project,
        "environment": args.env, "branch": args.branch, "pushes": args.pushes, "previews": args.previews,
    })
    print(c("✓", "32") + f" {made['app']} is made in {made['slug']} and is being deployed. Follow it with `tetra deploys list`.")
    return 0


def _print_app(app: dict) -> None:
    if not app["linked"]:
        print("not connected with GitHub")
        if app["canLink"]:
            print(c(f"{app['repository']} is connected, so the app can use it: --link", "90"))
        return
    print(f"{c(app['repository'], '1;36')}")
    print(f"  deploy on every push: {'on' if app['pushes'] else 'off'}")
    print(f"  previews of pull requests: {'on' if app['previews'] else 'off'}")
    for text in (app["problem"], app["note"]):
        if text:
            print(c(f"  {text}", "33"))


def cmd_github_app(args: argparse.Namespace) -> int:
    client = panel.client()

    def ask(method: str, body: dict | None = None) -> dict:
        return client.github_app(method, args.project, args.env, args.app, body)

    if args.unlink:
        if not args.yes:
            return die("pushes no longer deploy this app then, and its code is read from its address. Add --yes to do it.")
        ask("DELETE")
        print(c("✓", "32") + " the app no longer uses the connection with GitHub")
        return 0
    now = ask("GET")
    if not (args.link or args.pushes or args.previews):
        _print_app(now)
        return 0
    if not now["linked"] and not args.link:
        return die("this app doesn't use the connection with GitHub yet. Add --link to move it over; its own webhooks end.")
    # What isn't named stays as it is, and an app that moves over starts as a new one does.
    was = now if now["linked"] else {"pushes": True, "previews": False}
    changed = ask("PUT", {
        key: was[key] if (said := getattr(args, key)) is None else said == "on" for key in ("pushes", "previews")
    })
    _print_app(changed)
    if changed["oldWebhooks"]:
        print("  These webhooks are switched off. They can be deleted at GitHub:")
        for address in changed["oldWebhooks"]:
            print(f"    {address}")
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

    sp = github.add_parser("repositories", help="the connected repositories that an app can be made from")
    sp.add_argument("words", nargs="*", help="only those with this in their name")
    sp.add_argument("--page", type=int, default=1)
    sp.set_defaults(func=cmd_github_repositories)

    sp = github.add_parser("deploy", help="make an app from a connected repository (owners and admins)")
    sp.add_argument("repository", help="OWNER/NAME at GitHub")
    sp.add_argument("--name", default="", help="the app's name (default: the repository's)")
    sp.add_argument("--project", default="", help="the slug of a project that is there (default: a new one)")
    sp.add_argument("--env", default="production", help="the environment of the project")
    sp.add_argument("--branch", default="", help="default: the repository's main branch")
    sp.add_argument("--no-pushes", dest="pushes", action="store_false", help="don't deploy on every push")
    sp.add_argument("--previews", action="store_true", help="make a preview of every pull request")
    sp.set_defaults(func=cmd_github_deploy)

    sp = github.add_parser("app", help="whether an app uses the connection and what a push does, or change it")
    sp.add_argument("project", help="the project's slug")
    sp.add_argument("--app", help="the app, when the project has more than one")
    sp.add_argument("--env", default="production")
    sp.add_argument("--link", action="store_true", help="read its code through the connection. Its own webhooks end")
    sp.add_argument("--pushes", choices=["on", "off"], help="deploy on every push")
    sp.add_argument("--previews", choices=["on", "off"], help="a preview of every pull request")
    sp.add_argument("--unlink", action="store_true", help="no longer use the connection")
    sp.add_argument("--yes", action="store_true", help="do it")
    sp.set_defaults(func=cmd_github_app)
