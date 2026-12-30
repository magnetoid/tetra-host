"""Apps from Git and their deployments."""

import argparse
import contextlib
import json
import sys
import time
from typing import Any

import httpx

from tetra_cli import panel
from tetra_cli.client import TetraClient, TetraError
from tetra_cli.output import c, die


def _follow_deploy(client: TetraClient, deployment_id: str) -> dict:
    """Prints the build log until the deployment is over, and returns how it ended. A log can end
    before that: the panel stops one after 15 minutes. The next starts over, from its first line."""
    printed = 0
    while True:
        line = 0
        try:
            for event, data in client.stream_deploy_logs(deployment_id):
                if event == "log":
                    line += 1
                    if line > printed:
                        print(data)
                        printed = line
                elif event == "error":
                    raise TetraError(data.get("message") or "log stream failed")
        except httpx.TransportError:
            pass  # Whether the panel is still there shows below.
        status = client.deploy_status(deployment_id)
        if status["status"] not in {"queued", "building"}:
            return status
        time.sleep(2)


def cmd_deploys_git(args: argparse.Namespace) -> int:
    client = panel.client()
    start = client.deploy_git(
        args.git_url, name=args.name, ref=args.ref, port=args.port,
        environment_id=panel.placement(client, args),
    )
    deployment_id = start.get("deployment_id", "") if isinstance(start, dict) else ""
    if not deployment_id:
        return die("deploy did not start")
    print(c(f"-- building {args.name} (deployment {deployment_id}) --", "90"))
    status = _follow_deploy(client, deployment_id)
    if status["status"] == "ready":
        domain = status.get("domain", "")
        print(c("✓ deployed", "1;32") + (c(f"  https://{domain}", "90") if domain else ""))
        return 0
    cancelled = status["status"] == "cancelled"
    error = status.get("error") or ""
    code = die(error or ("the deployment was cancelled" if cancelled else "build failed"))
    private = "repository is private" in error or "panel's key" in error
    # Making a key throws away one that waits, which may be pasted at the Git host already.
    waits = None
    if private:
        with contextlib.suppress(TetraError):
            waits = (client.repository_key(args.git_url) or {}).get("waiting")
    if waits or "Git host isn't the one it was" in error:
        print(c(f"next: tetra deploys key check {args.git_url}", "90"), file=sys.stderr)
    elif private:
        print(c(f"a private repository needs a deploy key: tetra deploys key make {args.git_url}", "90"),
              file=sys.stderr)
    return code


def cmd_deploys_list(args: argparse.Namespace) -> int:
    rows = panel.client().native_deploys(project=args.app, limit=args.limit)
    if not isinstance(rows, list) or not rows:
        print(c("no deployments", "90"))
        return 0
    src_label = {"git": "platform", "app": "app"}
    # Whole ids: this is one page of many, so a start couldn't be looked up.
    for dep in rows:
        state = dep.get("status", "")
        tint = {"ready": "32", "error": "31", "building": "33"}.get(state, "90")
        source = dep.get("source", "git")
        print(
            f"{c(dep.get('id', ''), '1;36')}  {dep.get('project', '')}"
            f"  @{dep.get('ref', '')}  [{c(state, tint)}]"
            f"  {c(src_label.get(source, source), '35')}  {c(dep.get('domain', ''), '90')}"
        )
    return 0


def cmd_deploys_redeploy(args: argparse.Namespace) -> int:
    client = panel.client()
    result = client.redeploy(args.project, commit=args.commit)
    new_id = result.get("deployment_id", "") if isinstance(result, dict) else ""
    if not new_id:
        return die("deployment did not start")
    print(c("✓", "32") + f" deploying {args.project} (deployment {new_id})")
    return 0


_APP_SETTINGS = (
    ("repository", "Git repository"),
    ("branch", "branch that is deployed"),
    ("folder", "folder of the app inside the repository"),
    ("build_command", "build command"),
    ("start_command", "start command"),
    ("health_path", "page that must answer before a new version goes live"),
    ("health_seconds", "how long to wait for it"),
)


def cmd_deploys_settings(args: argparse.Namespace) -> int:
    """Show an app's settings, or change those that were given."""
    client = panel.client()
    changes = {name: getattr(args, name) for name, _ in _APP_SETTINGS if getattr(args, name) is not None}
    settings = client.app_settings_update(args.project, changes) if changes else client.app_settings(args.project)
    for name, _ in _APP_SETTINGS:
        print(f"{c(name.replace('_', '-'), '1;36')}  {settings.get(name) or c('not set', '90')}")
    if changes:
        print(c("✓", "32") + " saved; used from the next deployment")
    return 0


def _print_key_half(half: dict, note: str) -> None:
    print(f"{c(half.get('fingerprint', ''), '1;36')}  made {str(half.get('made_at', ''))[:10]}  {note}")


def _print_key_to_paste(key: dict) -> None:
    waiting = key.get("waiting") or {}
    print("Add this key to the repository as a deploy key:\n")
    print(waiting.get("public_key", ""))
    print()
    if key.get("add_url"):
        print(f"  {key['add_url']}")
    print("  Leave write access off. The panel only reads.")


def cmd_deploys_key_show(args: argparse.Namespace) -> int:
    key = panel.client().repository_key(args.repository)
    in_use, waiting = key.get("in_use"), key.get("waiting")
    if not in_use and not waiting:
        print(c("no key", "90") + f"  make one: tetra deploys key make {args.repository}")
        return 0
    print(c(key.get("address", ""), "90"))
    if in_use:
        checked = str(in_use.get("checked_at") or "")[:10]
        _print_key_half(in_use, f"in use, last checked {checked}" if checked else "in use")
    if waiting:
        _print_key_half(waiting, "waits until a check passes with it")
        print()
        _print_key_to_paste(key)
    if key.get("host_fingerprint"):
        print(c(f"Git host: {key['host_fingerprint']}", "90"))
    return 0


def cmd_deploys_key_make(args: argparse.Namespace) -> int:
    key = panel.client().make_repository_key(args.repository)
    _print_key_to_paste(key)
    if key.get("in_use"):
        print("  It takes the old one's place when a check passes with it.")
    print(f"\nThen: tetra deploys key check {args.repository}")
    return 0


def cmd_deploys_key_check(args: argparse.Namespace) -> int:
    found = panel.client().check_repository(args.repository)
    if found.get("reason") in {"old_key", "public"}:
        print(c("! ", "33") + found.get("message", ""))
        if found["reason"] == "old_key":
            print("  Keep the old one at the Git host until a check passes with the new one.")
        return 0
    if found.get("readable"):
        print(c("✓ ", "32") + found.get("message", ""))
        return 0
    code = die(found.get("message") or "The panel can't read it.")
    key = found.get("key") or {}
    if found.get("reason") == "host_changed" and key.get("offered_host_fingerprint"):
        print(f"  it was:    {key.get('host_fingerprint', '')}", file=sys.stderr)
        print(f"  it is now: {key['offered_host_fingerprint']}", file=sys.stderr)
        print("  If the host's own pages show the new one: "
              f"tetra deploys key accept-host {args.repository} {key['offered_host_fingerprint']}", file=sys.stderr)
    elif found.get("reason") == "key_lost" or (
        found.get("reason") == "no_access" and not key.get("in_use") and not key.get("waiting")
    ):
        print(f"  tetra deploys key make {args.repository}", file=sys.stderr)
    return code


def cmd_deploys_key_rm(args: argparse.Namespace) -> int:
    if not args.yes:
        return die("deploys of this repository stop unless it is public. Add --yes to remove its key.")
    panel.client().remove_repository_key(args.repository)
    print(c("✓", "32") + " removed. Remove it at the Git host too.")
    return 0


def cmd_deploys_key_accept_host(args: argparse.Namespace) -> int:
    panel.client().accept_git_host(args.repository, args.fingerprint)
    print(c("✓", "32") + " this is the Git host from now on")
    return 0


def cmd_deploys_rollback(args: argparse.Namespace) -> int:
    result = panel.client().rollback_deploy(args.deployment_id)
    new_id = result.get("deployment_id", "") if isinstance(result, dict) else ""
    if not new_id:
        return die("rollback did not start")
    print(c("✓", "32") + f" rollback started (deployment {new_id})")
    return 0


def cmd_deploys_cancel(args: argparse.Namespace) -> int:
    result = panel.client().cancel_deploy(args.deployment_id)
    status = result.get("status", "") if isinstance(result, dict) else ""
    if status != "cancelled":
        print(c("…", "33") + f" cancel requested; deployment is {status or 'unknown'}")
        return 0
    print(c("✓", "32") + f" cancelled deployment {args.deployment_id[:8]}")
    return 0


def cmd_deploys_env_list(args: argparse.Namespace) -> int:
    client = panel.client()
    rows = client.deploy_env(args.project)
    if not isinstance(rows, list) or not rows:
        print(c("no environment variables", "90"))
        rows = []
    for row in rows:
        lock = c(" 🔒", "33") if row.get("is_secret") else ""
        refs = row.get("references") or []
        arrow = c("  → " + ", ".join(refs), "90") if refs else ""
        print(f"{c(row.get('key', ''), '1;36')}={row.get('value', '')}{lock}{arrow}")
    _say_what_waits(client, args.project)
    return 0


def _say_what_waits(client: TetraClient, project: str) -> None:
    found = client.variables_waiting(project)
    if lost := found.get("unreadable"):
        print(c(
            f"Enter again: {', '.join(lost)}. The panel can't read or fill them in, and a deployment would fail.", "31"
        ))
    if not found.get("waiting"):
        return
    print(c("Changes wait. The app gets them with its next deployment, not with a restart.", "33"))
    deploy = f"tetra deploys redeploy {project}"
    print(
        f"Apply them without newer code: {deploy} --commit {found['applies']}" if found.get("applies")
        else f"Deploy its newest code: {deploy}"
    )


def cmd_deploys_env_refs(args: argparse.Namespace) -> int:
    targets = panel.client().deploy_references(args.project)
    if args.json:
        print(json.dumps(targets, indent=2))
        return 0
    if not isinstance(targets, list) or not targets:
        print(c("nothing to reference: no services in this app's environment", "90"))
        return 0
    for t in targets:
        print(f"{c(t.get('service', ''), '1;36')}  {c(t.get('engine', ''), '90')}")
        for field in t.get("fields", []):
            print(f"  ${{{{{t.get('service')}.{field}}}}}")
    print(c("use one as a value: tetra deploys env set APP KEY '${{service.field}}'", "90"))
    return 0


def cmd_deploys_env_set(args: argparse.Namespace) -> int:
    client = panel.client()
    client.deploy_env_set(
        args.project, args.key, args.value, is_secret=args.secret, is_build_time=args.build_time
    )
    print(c("✓", "32") + f" set {args.key}" + (c(" (secret)", "90") if args.secret else ""))
    _say_what_waits(client, args.project)
    return 0


def cmd_deploys_env_rm(args: argparse.Namespace) -> int:
    client = panel.client()
    client.deploy_env_rm(args.project, args.key)
    print(c("✓", "32") + f" removed {args.key}")
    _say_what_waits(client, args.project)
    return 0


def cmd_deploys_hook_create(args: argparse.Namespace) -> int:
    result = panel.client().create_deploy_hook(
        args.project, args.git_url, ref=args.ref, port=args.port,
        previews=not args.no_previews,
    )
    print(c("✓ webhook created", "1;32"))
    print(f"  URL:    {result.get('url', '')}")
    print(f"  Secret: {result.get('secret', '')}" + c("  (shown once — add to GitHub)", "90"))
    return 0


def cmd_deploys_hook_list(args: argparse.Namespace) -> int:
    rows = panel.client().deploy_hooks()
    if not isinstance(rows, list) or not rows:
        print(c("no webhooks", "90"))
        return 0
    for hook in rows:
        state = c("on", "32") if hook.get("enabled") else c("off", "31")
        print(f"{c(hook.get('id', '')[:8], '1;36')}  {hook.get('project', '')}  @{hook.get('ref', '')}  [{state}]  {c(hook.get('git_url', ''), '90')}")
    return 0


def cmd_deploys_hook_rm(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = panel.whole_id(args.hook_id, "webhook", client.deploy_hooks)
    client.delete_deploy_hook(wanted)
    print(c("✓", "32") + " removed webhook")
    return 0


def add_to(commands: Any) -> None:
    deploys = commands.add_parser("deploys", help="build & deploy git repos").add_subparsers(
        dest="deploys_cmd", required=True
    )
    sp = deploys.add_parser("list", help="list recent deployments")
    sp.add_argument("--app", help="only this app's")
    sp.add_argument("--limit", type=int, default=20)
    sp.set_defaults(func=cmd_deploys_list)
    sp = deploys.add_parser("redeploy", help="deploy an app from Git again")
    sp.add_argument("project")
    sp.add_argument("--commit", default="", help="an earlier commit, such as the live one to only apply variables (default: the newest of its branch)")
    sp.set_defaults(func=cmd_deploys_redeploy)
    sp = deploys.add_parser("settings", help="show or change how an app is fetched, built and checked")
    sp.add_argument("project")
    for name, text in _APP_SETTINGS:
        sp.add_argument(f"--{name.replace('_', '-')}", type=int if name == "health_seconds" else str, help=text)
    sp.set_defaults(func=cmd_deploys_settings)
    sp = deploys.add_parser("git", help="build and deploy a git repo (Dockerfile or Nixpacks)")
    sp.add_argument("git_url")
    sp.add_argument("--name", required=True)
    sp.add_argument("--ref", default="main")
    sp.add_argument("--port", type=int, default=3000)
    panel.add_placement_args(sp)
    sp.set_defaults(func=cmd_deploys_git)

    key = deploys.add_parser("key", help="the deploy key of a private repository").add_subparsers(
        dest="deploys_key_cmd", required=True
    )
    for name, text, func in (
        ("show", "the team's key for a repository", cmd_deploys_key_show),
        ("make", "make a new key to paste at the Git host", cmd_deploys_key_make),
        ("check", "whether the panel can read the repository now", cmd_deploys_key_check),
        ("rm", "remove the key", cmd_deploys_key_rm),
        ("accept-host", "the Git host changed its identity, and the new one is right", cmd_deploys_key_accept_host),
    ):
        sp = key.add_parser(name, help=text)
        sp.add_argument("repository", help="its address, such as github.com/acme/shop")
        if name == "rm":
            sp.add_argument("--yes", action="store_true")
        if name == "accept-host":
            sp.add_argument("fingerprint", help="the new one, as `key check` shows it")
        sp.set_defaults(func=func)

    sp = deploys.add_parser("rollback", help="redeploy a prior deployment's image (no rebuild)")
    sp.add_argument("deployment_id")
    sp.set_defaults(func=cmd_deploys_rollback)
    sp = deploys.add_parser("cancel", help="cancel a queued or building deploy")
    sp.add_argument("deployment_id")
    sp.set_defaults(func=cmd_deploys_cancel)

    env = deploys.add_parser("env", help="manage a native app's environment variables").add_subparsers(
        dest="deploys_env_cmd", required=True
    )
    sp = env.add_parser("list", help="list env vars (secrets masked), and whether changes wait")
    sp.add_argument("project")
    sp.set_defaults(func=cmd_deploys_env_list)
    sp = env.add_parser(
        "set", help="set an env var (the next deployment brings it, not a restart); a value may hold ${{service.field}}"
    )
    sp.add_argument("project")
    sp.add_argument("key")
    sp.add_argument("value")
    sp.add_argument("--secret", action="store_true", help="store encrypted + mask on read")
    sp.add_argument("--build-time", dest="build_time", action="store_true", help="give it to the build too, where it stays readable in the image (not with --secret)")
    sp.set_defaults(func=cmd_deploys_env_set)
    sp = env.add_parser("rm", help="remove an env var")
    sp.add_argument("project")
    sp.add_argument("key")
    sp.set_defaults(func=cmd_deploys_env_rm)
    sp = env.add_parser(
        "refs", help="services this app can reference as ${{service.field}} (same environment)"
    )
    sp.add_argument("project")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_deploys_env_refs)

    hook = deploys.add_parser("hook", help="manage GitHub push-to-deploy webhooks").add_subparsers(
        dest="deploys_hook_cmd", required=True
    )
    sp = hook.add_parser("create", help="create a webhook (prints URL + secret once)")
    sp.add_argument("project")
    sp.add_argument("--git-url", dest="git_url", required=True)
    sp.add_argument("--ref", default="main")
    sp.add_argument("--port", type=int, default=3000)
    sp.add_argument("--no-previews", dest="no_previews", action="store_true",
                    help="don't create preview environments for branch pushes")
    sp.set_defaults(func=cmd_deploys_hook_create)
    sp = hook.add_parser("list", help="list webhooks")
    sp.set_defaults(func=cmd_deploys_hook_list)
    sp = hook.add_parser("rm", help="delete a webhook")
    sp.add_argument("hook_id")
    sp.set_defaults(func=cmd_deploys_hook_rm)
