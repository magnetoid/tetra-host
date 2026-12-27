"""tetra — command-line client for Tetra Host (dashboard parity for the terminal)."""

import argparse
import base64
import contextlib
import getpass
import json
import os
import re
import socket
import sys
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any, TextIO
from urllib.parse import urlsplit

import httpx

from tetra_cli import __version__
from tetra_cli.client import TetraClient, TetraError
from tetra_cli.config import load_config, save_config, saved_key

# ── output helpers ────────────────────────────────────────────────────────

def _use_color() -> bool:
    return sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _use_color() else text


def status_color(value: str) -> str:
    v = (value or "").lower()
    if any(k in v for k in ("fail", "error", "cancel", "exited", "unhealthy")):
        return c(value, "31")  # red
    if any(k in v for k in ("finish", "success", "succeed", "running", "deployed", "active", "connected")):
        return c(value, "32")  # green
    if any(k in v for k in ("build", "progress", "queue", "deploy", "start", "pending", "degraded")):
        return c(value, "33")  # yellow
    return value


def print_table(headers: list[str], rows: list[list[str]]) -> None:
    if not rows:
        print(c("(none)", "90"))
        return
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(_plain(cell)))
    line = "  ".join(c(h.ljust(widths[i]), "1;90") for i, h in enumerate(headers))
    print(line)
    for row in rows:
        print("  ".join(_pad(cell, widths[i]) for i, cell in enumerate(row)))


def _plain(text: str) -> str:
    out, i = [], 0
    while i < len(text):
        if text[i] == "\033":
            while i < len(text) and text[i] != "m":
                i += 1
            i += 1
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def _pad(cell: str, width: int) -> str:
    return cell + " " * max(0, width - len(_plain(cell)))


# How long a computer stays signed in, and what the panel says to a sign-in it no longer takes.
LOGIN_DAYS = 90
_RAN_OUT = {"Invalid session token.", "Admin session is no longer valid."}

_PICTURES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".webp": "webp"}


def die(message: str) -> int:
    print(c("error: ", "1;31") + message, file=sys.stderr)
    return 1


# An id is a UUID. Lists show its first 8 characters.
_START_OF_ID = re.compile(r"[0-9a-f][0-9a-f-]{5,34}")


def _only_id(rows: list[dict], start: str, what: str) -> str:
    """The id of the one row that begins with ``start``."""
    found = [row["id"] for row in rows if row["id"].startswith(start)]
    if len(found) == 1:
        return found[0]
    if found:
        raise TetraError(f"more than one {what} starts with {start}. Type more of the id.")
    raise TetraError(f"no {what} {start}")


def _whole_id(wanted: str, what: str, rows: Callable[[], list[dict]]) -> str:
    """The panel takes only whole ids. ``rows`` is asked only for the start of one."""
    return _only_id(rows(), wanted, what) if _START_OF_ID.fullmatch(wanted) else wanted


def client_from_config(require_auth: bool = True) -> TetraClient:
    cfg = load_config()
    if require_auth and not cfg["token"]:
        raise TetraError("not logged in — run `tetra login` first")
    return TetraClient(cfg["url"], cfg["token"])


# ── command handlers ──────────────────────────────────────────────────────

def cmd_login(args: argparse.Namespace) -> int:
    cfg = load_config()
    url = (args.url or cfg["url"]).rstrip("/")
    email = args.email or input("Email: ").strip()
    password = args.password or getpass.getpass("Password: ")
    client = TetraClient(url)
    try:
        client.login(email, password, code=args.code)
    except TetraError as exc:
        if exc.status == 401 and str(exc) == "2fa_required":
            code = args.code or input("Two-factor code: ").strip()
            client.login(email, password, code=code)
        else:
            if exc.status == 401:
                print(
                    "Forgot it? Open the panel's sign-in page and choose Forgot your password.",
                    file=sys.stderr,
                )
            raise
    admin = client.me()
    key_id, until = _keep_signed_in(client)
    before_url, before_key, before_id = saved_key()
    path = save_config(url, client.token, key_id)
    # With the old key itself: the new sign-in may be another person's, who can't end it.
    if before_id and not _end_key(TetraClient(before_url, before_key), before_id):
        print(
            c("warning: ", "33") + f"this computer's previous key still works on {before_url}. "
            "End it there, on the profile it belongs to, under API keys.",
            file=sys.stderr,
        )
    print(c("✓", "32") + f" logged in as {admin.get('email')} ({url})")
    if key_id:
        print(c(f"  this computer stays signed in until {until}. End it with `tetra logout`", "90"))
    else:
        print(c("  this lasts a few hours: the panel made no key for this computer", "90"))
    print(c(f"  saved in {path}", "90"))
    return 0


def _keep_signed_in(client: TetraClient) -> tuple[str, str]:
    """Swap the sign-in, which lasts hours, for a key of this computer that lasts LOGIN_DAYS.
    The key's id and last day. Both are "" when the panel makes none, and the sign-in stays."""
    computer = socket.gethostname().split(".")[0] or "a computer"
    try:
        made = client.create_token(f"tetra on {computer}", expires_in_days=LOGIN_DAYS)
    except TetraError:
        return "", ""
    client.token = made["token"]
    day = datetime.fromisoformat(made["expires_at"])
    return made["id"], f"{day.day} {day:%B %Y}"


def _end_key(client: TetraClient, key_id: str) -> bool:
    """Whether the key is certainly ended. One the panel no longer has is."""
    try:
        client.revoke_token(key_id)
    except TetraError as exc:
        return exc.status in (401, 404)
    except httpx.TransportError:
        return False
    return True


def cmd_logout(args: argparse.Namespace) -> int:
    url, key, key_id = saved_key()
    ended = not key_id or _end_key(TetraClient(url, key), key_id)
    save_config(url or load_config()["url"], "")
    if not ended:
        return die(
            "signed out here, but the panel didn't answer, so the key still works. "
            "End it in the panel, on your profile under API keys."
        )
    print(c("✓", "32") + " signed out")
    return 0


def cmd_whoami(args: argparse.Namespace) -> int:
    admin = client_from_config().me()
    print(f"{admin.get('full_name')} <{admin.get('email')}>  tenant={admin.get('tenant_slug')}")
    return 0


def cmd_cf_services(args: argparse.Namespace) -> int:
    rows = client_from_config().cf_services()
    if not isinstance(rows, list) or not rows:
        print(c("no services", "90"))
        return 0
    for s in rows:
        print(
            f"{c(s.get('key', ''), '1;36')}  {s.get('name', '')}  "
            f"{c('[' + s.get('category', '') + ']', '90')}  "
            f"{c(s.get('description', ''), '90')}"
        )
    return 0


def cmd_cf_zones(args: argparse.Namespace) -> int:
    answer = client_from_config().cf_zones()
    if not answer.get("configured"):
        print(c("Cloudflare isn't set up on this platform", "90"))
        return 0
    for z in answer.get("zones") or []:
        plan = (
            f"{z['plan']}, {z.get('price', 0):g} {z.get('currency', '')} {z.get('frequency', '')}".rstrip()
            if z.get("plan") else "free plan"
        )
        services = ", ".join(z.get("services") or []) or "no services"
        print(f"{c(z.get('id', ''), '1;36')}  {z.get('name', '')}  {plan}  {c(services, '90')}")
    if not answer.get("zones"):
        print(c("no zones", "90"))
    if not answer.get("can_buy"):
        print(c("plans can't be bought here on this platform yet", "90"))
    return 0


def cmd_cf_plans(args: argparse.Namespace) -> int:
    rows = client_from_config().cf_zone_plans(args.zone_id)
    if not isinstance(rows, list) or not rows:
        print(c("no plans (or zone not accessible)", "90"))
        return 0
    for p in rows:
        mark = c("✓", "32") if p.get("is_subscribed") else " "
        print(f"{mark} {c(p.get('id', ''), '1;36')}  {p.get('name', '')}  "
              f"{p.get('price', 0)} {p.get('currency', '')}/{p.get('frequency', '')}")
    return 0


def cmd_cf_activate_plan(args: argparse.Namespace) -> int:
    r = client_from_config().cf_activate_plan(args.zone_id, args.rate_plan, args.frequency)
    print(c("✓", "32") + f" plan {args.rate_plan} → {r.get('state', 'requested')} "
          f"({r.get('price', 0)} {r.get('currency', '')}/{r.get('frequency', '')})")
    return 0


def cmd_cf_activate_service(args: argparse.Namespace) -> int:
    r = client_from_config().cf_activate_service(args.zone_id, args.service)
    print(c("✓", "32") + f" {r.get('service', args.service)}: {r.get('note', 'activated')}")
    return 0


def cmd_ai_models(args: argparse.Namespace) -> int:
    rows = client_from_config().ai_models()
    if not isinstance(rows, list) or not rows:
        print(c("no models (or OpenRouter not configured)", "90"))
        return 0
    for m in rows[: args.limit]:
        print(f"{c(m.get('id', ''), '1;36')}  {m.get('name', '')}  "
              f"{c('ctx ' + str(m.get('context_length', 0)), '90')}")
    print(c(f"\n{min(len(rows), args.limit)} of {len(rows)} models", "90"))
    return 0


def cmd_ai_keys(args: argparse.Namespace) -> int:
    rows = client_from_config().ai_keys()
    rows = _in_project(rows, args.project) if isinstance(rows, list) else rows
    if not isinstance(rows, list) or not rows:
        print(c("no AI keys provisioned", "90"))
        return 0
    for k in rows:
        state = c("disabled", "31") if k.get("disabled") else c("active", "32")
        limit = k.get("limit")
        print(f"{c(k.get('hash', ''), '1;36')}  {k.get('label') or k.get('name', '')}  "
              f"usage {k.get('usage', 0)}/{limit if limit is not None else '∞'}  [{state}]"
              f"{_project_note(k)}")
    return 0


def cmd_ai_move(args: argparse.Namespace) -> int:
    r = client_from_config().ai_move(args.hash, args.project)
    name = r.get("label", args.hash) if isinstance(r, dict) else args.hash
    print(c("✓", "32") + f" key '{name}' is now in {args.project}")
    return 0


def cmd_ai_provision(args: argparse.Namespace) -> int:
    r = client_from_config().ai_provision(
        args.label, limit=args.limit, limit_reset=args.reset, project=args.project
    )
    print(c("✓ AI key provisioned", "1;32") + f"  {r.get('label', '')} (hash {r.get('hash', '')})")
    if r.get("key"):
        print(c(f"  key: {r['key']}  (shown once — hand it to the tenant now)", "33"))
    return 0


def cmd_ai_limit(args: argparse.Namespace) -> int:
    disabled = True if args.disable else (False if args.enable else None)
    r = client_from_config().ai_update(args.hash, limit=args.limit, disabled=disabled)
    print(c("✓", "32") + f" key {args.hash} updated (limit={r.get('limit', '?')})")
    return 0


def cmd_ai_revoke(args: argparse.Namespace) -> int:
    client_from_config().ai_revoke(args.hash)
    print(c("✓", "32") + f" key {args.hash} revoked")
    return 0


def cmd_ai_status(args: argparse.Namespace) -> int:
    s = client_from_config().ai_status()
    if not isinstance(s, dict):
        return die("could not fetch AI status")
    mode = s.get("mode", "disabled")
    tint = {"gateway": "32", "keys": "36", "disabled": "31"}.get(mode, "90")
    print(c(f"AI mode: {mode}", "1;36") + f"  [{c(mode, tint)}]")
    if mode == "gateway":
        print(f"  shared credit: {c('$' + format(s.get('platform_credit_usd', 0), '.4f'), '32')}"
              f"  used ${s.get('platform_used_usd', 0):.4f}")
    return 0


def cmd_ai_chat(args: argparse.Namespace) -> int:
    r = client_from_config().ai_chat(args.model, args.prompt)
    if not isinstance(r, dict):
        return die("chat failed")
    choices = (r.get("completion") or {}).get("choices") or []
    text = (choices[0].get("message", {}).get("content", "") if choices else "").strip()
    print(text or c("(no content)", "90"))
    u = r.get("usage", {})
    print(c(f"\n— {u.get('model', '')}  {u.get('prompt_tokens', 0)}+{u.get('completion_tokens', 0)} tok"
            f"  billed ${u.get('billed_usd', 0):.5f}  balance ${r.get('balance_usd', 0):.4f}", "90"))
    return 0


def cmd_ai_usage(args: argparse.Namespace) -> int:
    r = client_from_config().ai_usage(args.days)
    if not isinstance(r, dict):
        return die("could not fetch usage")
    print(c(f"AI usage — last {args.days}d", "1;36")
          + f"  {r.get('total_requests', 0)} calls  billed {c('$' + format(r.get('total_billed_usd', 0), '.4f'), '32')}"
          + f"  cost ${r.get('total_cost_usd', 0):.4f}")
    for m in r.get("by_model", []):
        print(f"  {c(m.get('model', ''), '36')}  {m.get('requests', 0)} calls  ${m.get('billed_usd', 0):.4f}")
    return 0


def cmd_credits_balance(args: argparse.Namespace) -> int:
    r = client_from_config().credits_balance()
    if not isinstance(r, dict):
        return die("could not fetch balance")
    print(c(f"AI credit balance: ${r.get('balance_usd', 0):.4f}", "1;32"))
    for t in r.get("transactions", [])[:10]:
        sign = "+" if t.get("amount_usd", 0) >= 0 else ""
        print(f"  {c(t.get('kind', ''), '90')}  {sign}${t.get('amount_usd', 0):.4f}  {c(t.get('reference', ''), '90')}")
    return 0


def cmd_credits_topup(args: argparse.Namespace) -> int:
    r = client_from_config().credits_topup(args.tenant, args.amount)
    if not isinstance(r, dict):
        return die("top-up failed (platform-admin only)")
    print(c("✓", "32") + f" topped up {args.tenant} — new balance ${r.get('balance_usd', 0):.4f}")
    return 0


def cmd_storage_list(args: argparse.Namespace) -> int:
    rows = client_from_config().storage_buckets()
    rows = _in_project(rows, args.project) if isinstance(rows, list) else rows
    if not isinstance(rows, list) or not rows:
        print(c("no buckets", "90"))
        return 0
    for b in rows:
        print(f"{c(b.get('name', ''), '1;36')}  {c(b.get('endpoint', ''), '90')}{_project_note(b)}")
    return 0


def cmd_storage_move(args: argparse.Namespace) -> int:
    r = client_from_config().storage_move(args.name, args.project)
    name = r.get("label", args.name) if isinstance(r, dict) else args.name
    print(c("✓", "32") + f" bucket '{name}' is now in {args.project}")
    return 0


def cmd_storage_create(args: argparse.Namespace) -> int:
    r = client_from_config().storage_create(args.name, project=args.project)
    if not isinstance(r, dict):
        return die("bucket creation failed")
    print(c("✓ bucket created", "1;32") + f"  {r.get('name', '')}  ({r.get('endpoint', '')})")
    if r.get("secret_access_key"):
        print(c(f"  access_key_id:     {r.get('access_key_id', '')}", "33"))
        print(c(f"  secret_access_key: {r['secret_access_key']}  (shown once — save it now)", "33"))
    else:
        print(c("  (credentials not issued — R2 permission group not configured)", "90"))
    return 0


def cmd_storage_rm(args: argparse.Namespace) -> int:
    client_from_config().storage_delete(args.name)
    print(c("✓", "32") + f" bucket {args.name} deleted")
    return 0


def cmd_jobs_list(args: argparse.Namespace) -> int:
    rows = client_from_config().jobs_list()
    rows = _in_project(rows if isinstance(rows, list) else [], args.project)
    if not rows:
        print(c("no scheduled jobs" + (f" in {args.project}" if args.project else ""), "90"))
        return 0
    for j in rows:
        state = c("paused", "33") if not j.get("enabled") else c("on", "32")
        last = j.get("last_status") or "—"
        tint = {"ok": "32", "error": "31"}.get(last, "90")
        print(f"{c(j.get('id', '')[:8], '1;36')}  {j.get('name', '')}  {c(j.get('cron', ''), '35')}"
              f"  {j.get('method', '')} {c(j.get('url', ''), '90')}  [{state}]  last {c(last, tint)}"
              f"{_project_note(j)}")
    return 0


def cmd_jobs_create(args: argparse.Namespace) -> int:
    r = client_from_config().jobs_create(
        args.name, args.cron, args.url, method=args.method, project=args.project
    )
    if not isinstance(r, dict):
        return die("could not create job")
    where = f" in {args.project}" if args.project else ""
    print(c("✓ job created", "1;32") + f"  {r.get('name', '')} ({r.get('cron', '')}){where}")
    return 0


def cmd_jobs_move(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = _whole_id(args.job_id, "job", client.jobs_list)
    r = client.jobs_move(wanted, args.project)
    name = r.get("name", args.job_id) if isinstance(r, dict) else args.job_id
    print(c("✓", "32") + f" job '{name}' is now in {args.project}")
    return 0


def _in_project(rows: list, project: str) -> list:
    """With ``--project``, the rows of that project, or with ``-`` those of none."""
    if not project:
        return rows
    wanted = "" if project == "-" else project
    return [row for row in rows if (row.get("project") or "") == wanted]


def _project_note(row: dict) -> str:
    return f"  {c('project ' + row['project'], '90')}" if row.get("project") else ""


def cmd_jobs_rm(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = _whole_id(args.job_id, "job", client.jobs_list)
    client.jobs_delete(wanted)
    print(c("✓", "32") + f" job {args.job_id} deleted")
    return 0


def cmd_plugins_list(args: argparse.Namespace) -> int:
    rows = []
    for plugin in client_from_config().plugins(platform=args.platform):
        state = c("on", "32") if plugin["enabled"] else c("off", "90")
        if plugin.get("locked"):
            state = c("off (server settings)", "33")
        rows.append([plugin["key"], plugin["label"], state, ", ".join(plugin["requires"])])
    print_table(["KEY", "NAME", "STATE", "NEEDS"], rows)
    return 0


def _plugins_needing(key: str, plugins: list[dict]) -> list[dict]:
    """Plugins that are on and can't work without ``key``, directly or through another one."""
    gone = {key}
    found: list[dict] = []
    while True:
        more = [
            p for p in plugins
            if p["enabled"] and p["key"] not in gone and gone.intersection(p["requires"])
        ]
        if not more:
            return found
        found += more
        gone.update(p["key"] for p in more)


def cmd_plugins_switch(args: argparse.Namespace) -> int:
    client = client_from_config()
    plugins = client.plugins(platform=args.platform)
    plugin = next((p for p in plugins if p["key"] == args.plugin), None)
    if plugin is None:
        return die(f"no plugin called {args.plugin}; `tetra plugins list` shows them")
    label, others = plugin["label"], []
    if not args.enabled:
        others = _plugins_needing(args.plugin, plugins)
        if others:
            print(f"Also switches off: {', '.join(p['label'] for p in others)}")
        for p in (plugin, *others):
            if p["pauses"]:
                print(f"{p['label']}: {p['pauses']}")
        if not args.yes:
            where = "every team" if args.platform else "your team"
            print(f"Refusing to switch off {label} for {where} without --yes. Nothing is deleted.")
            return 1
    client.switch_plugin(
        args.plugin, args.enabled, together=[p["key"] for p in others], platform=args.platform
    )
    print(c("✓", "32") + f" {label} is {'on' if args.enabled else 'off'}")
    return 0


def cmd_plugins_settings(args: argparse.Namespace) -> int:
    client = client_from_config()
    plugin = next((p for p in client.plugins() if p["key"] == args.plugin), None)
    if plugin is None:
        return die(f"no plugin called {args.plugin}; `tetra plugins list` shows them")
    changes = {}
    for pair in args.change:
        name, equals, value = pair.partition("=")
        if not equals:
            return die(f"write a change as setting=value, not {pair}")
        changes[name] = value
    values = (
        client.change_plugin_settings(args.plugin, changes) if changes
        else client.plugin_settings(args.plugin)
    )
    if not plugin["settings"]:
        print(c(f"{plugin['label']} has nothing to set.", "90"))
        return 0
    print_table(["SETTING", "VALUE", "WHAT IT IS", "CHOICES"], [
        [s["key"], values[s["key"]] or "none", s["label"], " | ".join(x["value"] for x in s["choices"])]
        for s in plugin["settings"]
    ])
    return 0


def _ai_apps_note(member: dict) -> str:
    count = member.get("ai_apps") or 0
    return c(f"  {count} AI app{'' if count == 1 else 's'}", "90") if count else ""


def cmd_team_list(args: argparse.Namespace) -> int:
    data = client_from_config().team()
    if not isinstance(data, dict):
        return die("could not load team")
    members = data.get("members") or []
    invites = data.get("invites") or []
    print(c("members", "1"))
    for m in members:
        role = m.get("role", "")
        tint = {"owner": "32", "platform_admin": "33", "admin": "36"}.get(role, "90")
        state = "" if m.get("is_active") else c("  (deactivated)", "31")
        print(f"  {c(m.get('id', '')[:8], '1;36')}  {m.get('email', '')}  "
              f"{c(role, tint)}{state}{_ai_apps_note(m)}")
    if invites:
        print(c("pending invites", "1"))
        for i in invites:
            print(f"  {c(i.get('id', '')[:8], '1;36')}  {i.get('email', '')}  "
                  f"{c(i.get('role', ''), '35')}  {c('pending', '33')}")
    return 0


def cmd_team_invite(args: argparse.Namespace) -> int:
    client = client_from_config()
    r = client.team_invite(args.email, role=args.role)
    if not isinstance(r, dict) or not r.get("token"):
        return die("could not create invite")
    print(c("✓ invite created", "1;32") + f"  {args.email} ({args.role})")
    if r.get("emailed"):
        print(f"  An invitation is on its way to {args.email}. You can also send the link yourself:")
    else:
        print("  share this link (redeemed in the console):")
    _print_link(client, r.get("accept_url", ""))
    return 0


def cmd_team_revoke(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = _whole_id(args.invite_id, "invite", lambda: client.team()["invites"])
    client.team_revoke(wanted)
    print(c("✓", "32") + f" invite {args.invite_id} revoked")
    return 0


def cmd_team_role(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = _whole_id(args.member_id, "member", lambda: client.team()["members"])
    r = client.team_role(wanted, args.role)
    if not isinstance(r, dict):
        return die("could not change role")
    print(c("✓", "32") + f" {r.get('email', args.member_id)} is now {c(r.get('role', ''), '36')}")
    return 0


def cmd_team_remove(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = _whole_id(args.member_id, "member", lambda: client.team()["members"])
    r = client.team_remove(wanted)
    if not isinstance(r, dict):
        return die("could not remove member")
    print(c("✓", "32") + f" {r.get('email', args.member_id)} removed (deactivated)")
    return 0


def cmd_team_disconnect_ai(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = _whole_id(args.member_id, "member", lambda: client.team()["members"])
    count = client.team_disconnect_ai(wanted).get("disconnected", 0)
    print(c("✓", "32") + f" disconnected {count} AI app{'' if count == 1 else 's'}")
    return 0


def cmd_team_activity(args: argparse.Namespace) -> int:
    data = client_from_config().team_activity(
        limit=args.limit, before=args.before or "", project=args.project or ""
    )
    events = data.get("events", []) if isinstance(data, dict) else []
    if not events:
        print(c("nothing has happened yet", "90"))
        return 0
    for e in events:
        ts = (e.get("at", "") or "")[:19].replace("T", " ")
        through = f" through {e['through']}" if e.get("through") else ""
        print(
            f"{c(ts, '90')}  {e.get('actor', '')}{through}  {c(e.get('action', ''), '1;36')}  "
            f"{e.get('target', '')}  {c(e.get('details', ''), '90')}".rstrip()
        )
    if data.get("more"):
        of = f" --project {args.project}" if args.project else ""
        print(c(f"older: tetra team activity{of} --before {events[-1].get('at', '')}", "90"))
    return 0


def cmd_team_rename(args: argparse.Namespace) -> int:
    r = client_from_config().team_rename(args.name)
    if not isinstance(r, dict):
        return die("could not rename the team")
    print(c("✓", "32") + f" the team is now {c(r.get('name', ''), '36')}")
    return 0


def cmd_sso_show(args: argparse.Namespace) -> int:
    r = client_from_config().sso_get()
    if not isinstance(r, dict):
        return die("could not load SSO config")
    if not r.get("configured"):
        print(c("single sign-on: not configured", "90"))
        return 0
    state = c("enabled", "32") if r.get("enabled") else c("disabled", "33")
    print(f"{c(r.get('provider_label', 'OIDC'), '1')}  [{state}]")
    print(f"  issuer   {c(r.get('issuer', ''), '36')}")
    print(f"  client   {r.get('client_id', '')}")
    print(f"  secret   {'stored' if r.get('has_secret') else c('none', '31')}")
    print(f"  domains  {r.get('allowed_domains', '') or c('(any)', '90')}")
    print(f"  role     {r.get('default_role', 'member')}")
    return 0


def cmd_sso_set(args: argparse.Namespace) -> int:
    body = {
        "issuer": args.issuer,
        "client_id": args.client_id,
        "client_secret": args.client_secret or "",
        "allowed_domains": args.domains or "",
        "default_role": args.role,
        "provider_label": args.label,
        "enabled": not args.disabled,
    }
    r = client_from_config().sso_set(body)
    if not isinstance(r, dict):
        return die("could not save SSO config")
    print(c("✓ SSO config saved", "1;32") + f"  ({'enabled' if r.get('enabled') else 'disabled'})")
    return 0


def cmd_sso_disable(args: argparse.Namespace) -> int:
    client_from_config().sso_delete()
    print(c("✓", "32") + " SSO config removed")
    return 0


def _fmt_cents(cents: int) -> str:
    return f"${cents / 100:.2f}"


def cmd_billing_pricing(args: argparse.Namespace) -> int:
    rows = client_from_config().billing_pricing()
    if not isinstance(rows, list) or not rows:
        print(c("no pricing rules set", "90"))
        return 0
    for r in rows:
        print(f"{c(r.get('offering_key', ''), '1;36')}  {r.get('rule', '')}={r.get('rule_value', 0)}  "
              f"wholesale {_fmt_cents(r.get('wholesale_cost_cents', 0))} → "
              f"resale {c(_fmt_cents(r.get('resale_price_cents', 0)), '32')}  [{r.get('cost_shape', '')}]")
    return 0


def cmd_billing_set_price(args: argparse.Namespace) -> int:
    r = client_from_config().billing_set_price(
        args.offering, provider=args.provider or "", cost_shape=args.shape,
        wholesale_cost_cents=args.wholesale_cents, unit=args.unit or "",
        rule=args.rule, rule_value=args.value,
    )
    print(c("✓", "32") + f" {r.get('offering_key', '')}: {r.get('rule', '')}={r.get('rule_value', 0)} → "
          f"resale {_fmt_cents(r.get('resale_price_cents', 0))}")
    return 0


def cmd_billing_quote(args: argparse.Namespace) -> int:
    r = client_from_config().billing_quote(args.offering, wholesale_cents=args.wholesale_cents)
    print(f"{c(r.get('offering_key', ''), '1;36')}  wholesale {_fmt_cents(r.get('wholesale_cost_cents', 0))} → "
          f"resale {c(_fmt_cents(r.get('resale_price_cents', 0)), '1;32')}  "
          f"(margin {_fmt_cents(r.get('margin_cents', 0))}, {r.get('rule', '')} {r.get('rule_value', 0)})")
    return 0


def cmd_billing_charges(args: argparse.Namespace) -> int:
    rows = client_from_config().billing_charges()
    if not isinstance(rows, list) or not rows:
        print(c("no charges recorded", "90"))
        return 0
    for ch in rows:
        print(f"{c((ch.get('created_at', '') or '')[:19], '90')}  {c(ch.get('offering_key', ''), '1;36')}  "
              f"resale {_fmt_cents(ch.get('resale_price_cents', 0))} "
              f"(margin {_fmt_cents(ch.get('margin_cents', 0))})  [{ch.get('status', '')}]")
    return 0


def _plain_cell(text: str) -> str:
    """Spreadsheets run a cell that starts like a formula. An apostrophe in front makes it text."""
    return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def cmd_audit(args: argparse.Namespace) -> int:
    data = client_from_config().audit(
        limit=args.limit, action=args.action or "", actor=args.actor or ""
    )
    events = data.get("events", []) if isinstance(data, dict) else []
    if getattr(args, "csv", False):
        import csv
        import sys

        writer = csv.writer(sys.stdout)
        writer.writerow(["created_at", "actor_email", "action", "target", "details", "team", "through"])
        for e in events:
            writer.writerow([
                _plain_cell(e.get(column) or "")
                for column in (
                    "created_at", "actor_email", "action", "target", "details", "team", "through"
                )
            ])
        return 0
    if not events:
        print(c("no audit events", "90"))
        return 0
    for e in events:
        ts = (e.get("created_at", "") or "")[:19].replace("T", " ")
        print(
            f"{c(ts, '90')}  {c(e.get('action', ''), '1;36')}  "
            f"{e.get('actor_email', '')}"
            + (f" ({e['team']})" if e.get("team") else "")
            + (f" through {e['through']}" if e.get("through") else "")
            + f" → {e.get('target', '')}"
            + (f"  {c(e.get('details', ''), '90')}" if e.get("details") else "")
        )
    print(c(f"\n{len(events)} of {data.get('total', len(events))} events", "90"))
    return 0


def cmd_account(args: argparse.Namespace) -> int:
    a = client_from_config().me()
    print(f"{c('name', '90')}    {a.get('full_name', '')}")
    print(f"{c('email', '90')}   {a.get('email', '')}")
    print(f"{c('role', '90')}    {a.get('role', '')}")
    print(f"{c('tenant', '90')}  {a.get('tenant_name', '')} ({a.get('tenant_slug', '')})")
    if a.get("last_login_at"):
        print(f"{c('last sign-in', '90')}  {a['last_login_at'][:16].replace('T', ' ')}")
    return 0


def cmd_account_update(args: argparse.Namespace) -> int:
    current = client_from_config().me()
    full_name = args.name if args.name is not None else current.get("full_name", "")
    email = args.email if args.email is not None else current.get("email", "")
    # You sign in with it, so another one needs your password.
    other = email.strip().lower() != current.get("email", "")
    password = getpass.getpass("Current password: ") if other else ""
    a = client_from_config().account_update(full_name, email, password)
    print(c("✓", "32") + f" account updated: {a.get('full_name', '')} <{a.get('email', '')}>")
    return 0


def cmd_account_photo(args: argparse.Namespace) -> int:
    if args.remove:
        client_from_config().account_photo("")
        print(c("✓", "32") + " photo removed")
        return 0
    if not args.file:
        return die("name a picture, or use --remove")
    kind = _PICTURES.get(os.path.splitext(args.file)[1].lower())
    if kind is None:
        return die("use a PNG, JPEG or WebP picture")
    try:
        with open(args.file, "rb") as picture:
            data = base64.b64encode(picture.read()).decode()
    except OSError as exc:
        return die(f"{args.file} can't be read: {exc.strerror}")
    client_from_config().account_photo(f"data:image/{kind};base64,{data}")
    print(c("✓", "32") + " photo changed")
    return 0


def cmd_account_password(args: argparse.Namespace) -> int:
    current = getpass.getpass("Current password: ")
    new = getpass.getpass("New password (min 10 chars): ")
    confirm = getpass.getpass("Confirm new password: ")
    if new != confirm:
        print(c("passwords do not match", "31"))
        return 1
    client = client_from_config()
    token = client.account_password(current, new).get("token")
    # A computer that holds a sign-in and no key: the old one has just ended.
    if token and saved_key()[1] == client.token:
        save_config(client.base, token)
    print(c("✓", "32") + " password changed")
    print("  You're signed out on every other device. API keys keep working until you end them.")
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    data = client_from_config().dashboard()
    m = data.get("metrics", {})
    print(c("Metrics", "1") + f"  projects={m.get('projects')} unhealthy={m.get('unhealthy_projects')} "
          f"mail_domains={m.get('mail_domains')} dns_zones={m.get('dns_zones')} admins={m.get('admins')}")
    rows = [[p["name"], status_color(p["status"]), p.get("detail", "")] for p in data.get("providers", [])]
    print_table(["PROVIDER", "STATUS", "DETAIL"], rows)
    return 0


NOT_COUNTED = (
    "Nothing counted yet. An app deployed before the panel counted requests starts with its next deployment."
)


def cmd_analytics(args: argparse.Namespace) -> int:
    client = client_from_config()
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
    data = client_from_config().app_errors(args.project)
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


def _say_not_connected(data: dict, file: TextIO | None = None) -> list[str]:
    """Names the providers behind an answer that aren't connected. Returns the states of those."""
    away = [p for p in data.get("providers", []) if p.get("status") != "connected"]
    for p in away:
        reason = p.get("detail", "") or p.get("status", "")
        print(c(f"! {p.get('name', '')}: {reason}", "33"), file=file)
    return [p.get("status", "") for p in away]


def cmd_dns_zones(args: argparse.Namespace) -> int:
    data = client_from_config().dns()
    if away := _say_not_connected(data, sys.stderr):
        return int("degraded" in away)
    rows = [[z["id"], z["name"], status_color(z.get("status", "")), z.get("account_name", "")]
            for z in data.get("zones", [])]
    print_table(["ZONE ID", "NAME", "STATUS", "ACCOUNT"], rows)
    return 0


def cmd_dns_records(args: argparse.Namespace) -> int:
    data = client_from_config().dns(zone=args.zone)
    if away := _say_not_connected(data, sys.stderr):
        return int("degraded" in away)
    rows = [[r["id"], r["type"], r["name"], r.get("content", ""), str(r.get("ttl", "")), (r.get("use") or {}).get("label", "")]
            for r in data.get("records", [])]
    print_table(["RECORD", "TYPE", "NAME", "CONTENT", "TTL", "FOR"], rows)
    return 0


def _priority(kind: str, priority: int | None) -> int | None:
    """An MX record has to have one."""
    return 10 if priority is None and kind.upper() == "MX" else priority


def cmd_dns_add(args: argparse.Namespace) -> int:
    client_from_config().dns_add(
        args.zone, args.type, args.name, args.content, ttl=args.ttl, proxied=args.proxied,
        priority=_priority(args.type, args.priority),
    )
    print(c("✓", "32") + f" {args.type} {args.name} -> {args.content}")
    return 0


def cmd_dns_edit(args: argparse.Namespace) -> int:
    """The panel replaces the whole record, so what wasn't given is taken from it as it is now."""
    client = client_from_config()
    data = client.dns(zone=args.zone, refresh=True)
    record = next((r for r in data.get("records", []) if r["id"] == args.record), None)
    if record is None:
        _say_not_connected(data, sys.stderr)
        return die(f"no record {args.record} in this zone. See: tetra dns records {args.zone}")
    kind = args.type.upper()
    proxied, priority = args.proxied, args.priority
    if proxied is None:
        proxied = bool(record["proxied"]) and kind in {"A", "AAAA", "CNAME"}
    # The content of an SRV record can begin with a priority: "10 5 5060 sip.example.com".
    if priority is None and (kind == "MX" or (kind == "SRV" and len(args.content.split()) < 4)):
        priority = record["priority"]
    client.dns_update(
        args.zone,
        args.record,
        args.type,
        args.name,
        args.content,
        ttl=record["ttl"] if args.ttl is None else args.ttl,
        proxied=proxied,
        priority=_priority(kind, priority),
        was={k: record[k] for k in ("type", "name", "content", "ttl", "proxied", "priority")},
    )
    print(c("✓", "32") + f" updated {args.type} {args.name} -> {args.content}")
    return 0


def cmd_dns_rm(args: argparse.Namespace) -> int:
    client_from_config().dns_rm(args.zone, args.record)
    print(c("✓", "32") + f" deleted {args.record}")
    return 0


def cmd_cf_settings(args: argparse.Namespace) -> int:
    data = client_from_config().zone_settings(args.zone)
    print_table(["SETTING", "VALUE"], [[key, status_color(str(value))] for key, value in data.items()])
    return 0


def cmd_cf_set(args: argparse.Namespace) -> int:
    client_from_config().zone_set(args.zone, args.setting, args.value)
    print(c("✓", "32") + f" {args.setting} = {args.value}")
    return 0


def cmd_cf_dnssec(args: argparse.Namespace) -> int:
    client_from_config().zone_dnssec(args.zone, args.status)
    print(c("✓", "32") + f" DNSSEC {args.status}")
    return 0


def cmd_cf_purge(args: argparse.Namespace) -> int:
    client_from_config().zone_purge(args.zone, everything=True)
    print(c("✓", "32") + " cache purge requested")
    return 0


def cmd_cf_analytics(args: argparse.Namespace) -> int:
    data = client_from_config().zone_analytics(args.zone, days=args.days)
    totals = data.get("totals", {})
    print(
        c("Totals", "1")
        + f"  requests={totals.get('requests', 0)} cached={totals.get('cached_requests', 0)} "
        f"bytes={totals.get('bytes', 0)} threats={totals.get('threats', 0)} uniques={totals.get('uniques', 0)}"
    )
    rows = [
        [p.get("date", ""), str(p.get("requests", 0)), str(p.get("cached_requests", 0)),
         str(p.get("threats", 0)), str(p.get("uniques", 0))]
        for p in data.get("points", [])
    ]
    print_table(["DATE", "REQUESTS", "CACHED", "THREATS", "UNIQUES"], rows)
    return 0


def cmd_dns_export(args: argparse.Namespace) -> int:
    data = client_from_config().dns_export(args.zone)
    bind = data.get("bind", "") if isinstance(data, dict) else ""
    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(bind)
        count = data.get("record_count", 0) if isinstance(data, dict) else 0
        print(c("✓", "32") + f" exported {count} records -> {args.output}")
    else:
        sys.stdout.write(bind if bind.endswith("\n") or not bind else bind + "\n")
    return 0


def cmd_dns_import(args: argparse.Namespace) -> int:
    try:
        with open(args.file, encoding="utf-8") as handle:
            bind = handle.read()
    except OSError as exc:
        return die(f"cannot read {args.file}: {exc}")
    result = client_from_config().dns_import(args.zone, bind)
    print(c("✓", "32") + " " + str(result.get("message", "records imported") if isinstance(result, dict) else "records imported"))
    return 0


def cmd_apps_catalog(args: argparse.Namespace) -> int:
    data = client_from_config().apps_catalog(search=args.search, category=args.category)
    rows = [
        [t["slug"], t.get("name", ""), t.get("category", ""), ", ".join(t.get("tags", [])[:3])]
        for t in data
    ]
    print_table(["SLUG", "NAME", "CATEGORY", "TAGS"], rows)
    print(c(f"  {len(data)} apps", "90"))
    return 0


def cmd_apps_list(args: argparse.Namespace) -> int:
    data = client_from_config().apps()
    rows = [
        [a["project"], a.get("name", ""), status_color(a.get("status", "unknown")), a.get("domain", "")]
        for a in data
    ]
    print_table(["PROJECT", "NAME", "STATUS", "DOMAIN"], rows)
    return 0


def cmd_apps_install(args: argparse.Namespace) -> int:
    client = client_from_config()
    result = client.apps_install(
        args.slug, name=args.name, domain=args.domain, environment_id=_placement(client, args)
    )
    project = result.get("project", "") if isinstance(result, dict) else ""
    print(c("✓", "32") + f" {result.get('message', 'installed') if isinstance(result, dict) else 'installed'}"
          + (f"  project={project}" if project else ""))
    if isinstance(result, dict) and result.get("domain"):
        print(c(f"  {result['domain']}", "90"))
    return 0


def cmd_apps_start(args: argparse.Namespace) -> int:
    client_from_config().apps_start(args.project)
    print(c("✓", "32") + f" started {args.project}")
    return 0


def cmd_apps_stop(args: argparse.Namespace) -> int:
    client_from_config().apps_stop(args.project)
    print(c("✓", "32") + f" stopped {args.project}")
    return 0


def cmd_apps_restart(args: argparse.Namespace) -> int:
    client_from_config().apps_restart(args.project)
    print(c("✓", "32") + f" restarted {args.project}")
    return 0


def cmd_apps_volumes(args: argparse.Namespace) -> int:
    if args.action:
        return _change_volume(args)
    result = client_from_config().apps_volumes(args.project)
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
    client = client_from_config()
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
    client_from_config().apps_rm(args.project, volumes=args.volumes)
    print(c("✓", "32") + f" removed {args.project}")
    return 0


def cmd_apps_logs(args: argparse.Namespace) -> int:
    result = client_from_config().apps_logs(
        args.project, lines=args.lines, period=args.period, times=args.times
    )
    print(result.get("logs", "") if isinstance(result, dict) else result)
    return 0


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def _db_id(client, ref: str) -> str:
    """Accept a database name or id."""
    for db in client.databases():
        if ref in (db["id"], db["name"]):
            return db["id"]
    raise TetraError(f"no database named {ref}")


def cmd_db_engines(args: argparse.Namespace) -> int:
    rows = [
        [e["key"], e["label"], ", ".join(e["versions"]), "yes" if e["supports_backup"] else "no"]
        for e in client_from_config().db_engines()
    ]
    print_table(["ENGINE", "NAME", "VERSIONS", "BACKUPS"], rows)
    return 0


def cmd_db_list(args: argparse.Namespace) -> int:
    rows = [
        [d["name"], f"{d['engine_label']} {d['version']}", status_color(d.get("status", "unknown")),
         f"{d['host']}:{d['port']}", d["backup_cron"] or "off"]
        for d in client_from_config().databases()
    ]
    print_table(["NAME", "ENGINE", "STATUS", "HOST", "BACKUPS"], rows)
    return 0


def cmd_db_create(args: argparse.Namespace) -> int:
    client = client_from_config()
    d = client.db_create(
        args.name, args.engine, args.version, environment_id=_placement(client, args)
    )
    print(c("✓", "32") + f" created {d['name']} ({d['engine_label']} {d['version']})")
    print(c(f"  reachable from your apps at {d['host']}:{d['port']}", "90"))
    print(c(f"  tetra db link {d['name']} <app>   puts DATABASE_URL on an app", "90"))
    return 0


def _print_database(d: dict[str, Any]) -> None:
    for key, value in [
        ("name", d["name"]), ("engine", f"{d['engine_label']} {d['version']}"),
        ("status", status_color(d["status"])), ("host", f"{d['host']}:{d['port']}"),
        ("backups", f"{d['backup_cron'] or 'off'} (keep {d['backup_keep']})"), ("id", d["id"]),
    ]:
        print(f"{key:<8} {value}")


def cmd_db_show(args: argparse.Namespace) -> int:
    client = client_from_config()
    _print_database(client.db_get(_db_id(client, args.database)))
    return 0


def cmd_db_connection(args: argparse.Namespace) -> int:
    client = client_from_config()
    conn = client.db_connection(_db_id(client, args.database))
    print(conn["url"])
    return 0


def cmd_db_link(args: argparse.Namespace) -> int:
    client = client_from_config()
    result = client.db_link(_db_id(client, args.database), args.app, args.key)
    print(c("✓", "32") + f" {result.get('message', 'linked')}")
    return 0


def cmd_db_control(args: argparse.Namespace) -> int:
    client = client_from_config()
    result = client.db_control(_db_id(client, args.database), args.db_action)
    print(c("✓", "32") + f" {result.get('message', args.db_action)}")
    return 0


def cmd_db_rm(args: argparse.Namespace) -> int:
    if not args.yes:
        print(f"Refusing to delete {args.database} without --yes (removes its data and backups).")
        return 1
    client = client_from_config()
    client.db_rm(_db_id(client, args.database))
    print(c("✓", "32") + f" removed {args.database}, its data and its backups")
    return 0


def cmd_db_backups(args: argparse.Namespace) -> int:
    client = client_from_config()
    rows = []
    for b in client.db_backups(_db_id(client, args.database)):
        restore = b["restore_status"] and f"restore {b['restore_status']}"
        rows.append([b["id"][:8], b["created_at"][:16].replace("T", " "), b["trigger"],
                     status_color(b["status"]), _size(b["size_bytes"]), restore or b["error"][:40]])
    print_table(["ID", "CREATED (UTC)", "TRIGGER", "STATUS", "SIZE", "NOTE"], rows)
    return 0


def _backup_id(client, database_id: str, ref: str) -> str:
    return _only_id(client.db_backups(database_id), ref, "backup")


def cmd_db_backup(args: argparse.Namespace) -> int:
    client = client_from_config()
    b = client.db_backup(_db_id(client, args.database))
    print(c("✓", "32") + f" backup {b['id'][:8]} started; check it with: tetra db backups {args.database}")
    return 0


def cmd_db_restore(args: argparse.Namespace) -> int:
    if not args.yes:
        print(f"Refusing to restore without --yes (replaces the current data in {args.database}).")
        return 1
    client = client_from_config()
    database_id = _db_id(client, args.database)
    client.db_restore(database_id, _backup_id(client, database_id, args.backup))
    print(c("✓", "32") + f" restore started; check it with: tetra db backups {args.database}")
    return 0


def cmd_db_backup_rm(args: argparse.Namespace) -> int:
    client = client_from_config()
    database_id = _db_id(client, args.database)
    client.db_backup_rm(database_id, _backup_id(client, database_id, args.backup))
    print(c("✓", "32") + " backup deleted")
    return 0


def cmd_db_schedule(args: argparse.Namespace) -> int:
    client = client_from_config()
    if "/" in args.database:
        # A database name has no slash: this is <project>/<environment>.
        if args.cron or args.keep is not None or args.off:
            return die("For an environment, use --time and --days.")
        env_id = _environment_id(client, args.database, getattr(args, "team", None))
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


def _off_server(b: dict) -> str:
    """Where the copy off the server is, in a word or two."""
    if b["away"]:
        return "yes"
    return {"error": "failed, trying again", "waiting": "waiting", "running": "copying"}.get(
        b["away_status"], "no"
    )


def _utc_minute(when: str | None) -> str:
    return when[:16].replace("T", " ") if when else "never"


def cmd_backup_list(args: argparse.Namespace) -> int:
    client = client_from_config()
    env_id = _environment_id(client, args.project, args.team)
    rows = client.backup_history(env_id) if args.all else [
        item["last"] or {**item, "app": app["app"], "id": "", "created_at": None}
        for app in client.backups(env_id)["apps"] for item in app["items"]
    ]
    print_table(
        ["ID", "APP", "WHAT", "MADE (UTC)", "STATUS", "SIZE", "HERE", "OFF THE SERVER", "NOTE"],
        [
            [
                b["id"][:8], b["app"], b["label"], _utc_minute(b["created_at"]),
                *([status_color(b["status"]), _size(b["size_bytes"]), "yes" if b["here"] else "no",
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
    client = client_from_config()
    started = client.back_up_now(_environment_id(client, args.project, args.team), args.days)
    print(c("✓", "32") + f" {len(started)} backups started; see them with: tetra backup list {args.project}")
    return 0


def cmd_backup_restore(args: argparse.Namespace) -> int:
    client = client_from_config()
    env_id = _environment_id(client, args.project, args.team)
    found = [b for b in client.backup_history(env_id) if b["id"].startswith(args.backup)]
    if len(found) != 1:
        return die(f"{'no' if not found else 'more than one'} backup {args.backup}")
    backup = found[0]
    app = backup["app"]
    print(
        f"This puts back {backup['label']} of {app} as it was {_utc_minute(backup['created_at'])} UTC.\n"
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
    client = client_from_config()
    env_id = _environment_id(client, args.project, args.team)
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
    before = f"the last good one {_utc_minute(good['created_at'])} UTC" if good else ""
    if mail["found"] is False:
        gone = "Mailcow isn't on this server, so the panel doesn't back up its mail"
        return ", ".join(part for part in (gone, before) if part)
    last = mail["backups"][0] if mail["backups"] else None
    said = [
        f"{last['status']}, {_utc_minute(last['created_at'])} UTC, off the server: {_off_server(last)}"
        if last else "not backed up yet",
        "once a day" if mail["every_hours"] == 24 else f"every {mail['every_hours']} hours",
        last["error"] if last else "", before if last and last["status"] == "error" else "", mail["problem"],
    ]
    return ", ".join(part for part in said if part)


def cmd_backup_mail(args: argparse.Namespace) -> int:
    client = client_from_config()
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
    s = client_from_config().backup_status()
    storage = s["storage"]
    print(f"Recovery key  {'confirmed' if s['recovery_key_confirmed_at'] else 'not confirmed yet'}")
    if storage["connected"]:
        state = "protected" if storage["protected"] else "not protected"
        print(f"Storage       {storage['bucket']}, {state}. {storage['problem']}".rstrip())
    else:
        print("Storage       not connected: nothing is kept off the server")
    panel = s["panel"][0] if s["panel"] else None
    print("The panel     " + (
        f"{panel['status']}, {_utc_minute(panel['created_at'])} UTC, off the server: {_off_server(panel)}"
        if panel else "not backed up yet"
    ))
    print("The mail      " + _mail_server(s["mail"]))
    print(f"Free space    {_size(s['free_bytes'])}\n")
    print_table(
        ["TEAM", "LAST GOOD (UTC)", "FAILED", "NO COPY OFF THE SERVER", "HERE", "OFF THE SERVER"],
        [[t["team"], _utc_minute(t["last_at"]), str(t["failed"]), str(t["late"]),
          _size(t["here_bytes"]), _size(t["away_bytes"])] for t in s["teams"]],
    )
    return 0


def cmd_apps_compute(args: argparse.Namespace) -> int:
    result = client_from_config().apps_compute(args.project)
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


def cmd_plans_list(args: argparse.Namespace) -> int:
    plans = client_from_config().plans(include_archived=args.include_archived)
    rows = [
        [
            str(p.get("id", "")),
            p.get("key", ""),
            p.get("name", ""),
            f"{p.get('price_cents', 0) / 100:.2f} {p.get('currency', '')}",
            str(p.get("max_apps", "")),
            str(p.get("max_domains", "")),
            c("archived", "31") if p.get("is_archived") else c("active", "32"),
        ]
        for p in plans
    ]
    print_table(["ID", "KEY", "NAME", "PRICE", "MAX APPS", "MAX DOMAINS", "STATUS"], rows)
    return 0


def cmd_plans_create(args: argparse.Namespace) -> int:
    fields: dict = {
        "key": args.key,
        "name": args.name,
        "price_cents": args.price_cents,
        "currency": args.currency,
        "max_apps": args.max_apps,
        "max_domains": args.max_domains,
        "cpu_millicores": args.cpu_millicores,
        "mem_mb": args.mem_mb,
        "disk_mb": args.disk_mb,
    }
    if args.description is not None:
        fields["description"] = args.description
    if args.sort_order is not None:
        fields["sort_order"] = args.sort_order
    for attr in ("max_mailboxes", "mail_storage_mb"):
        if getattr(args, attr) is not None:
            fields[attr] = getattr(args, attr)
    plan = client_from_config().plan_create(**fields)
    print(c("✓", "32") + f" plan created: {plan.get('key')} (id={plan.get('id')})")
    return 0


def cmd_plans_edit(args: argparse.Namespace) -> int:
    fields: dict = {}
    for attr in ("name", "description", "price_cents", "currency", "max_apps", "max_domains",
                 "cpu_millicores", "mem_mb", "disk_mb", "sort_order", "max_mailboxes",
                 "mail_storage_mb"):
        val = getattr(args, attr, None)
        if val is not None:
            fields[attr] = val
    if not fields:
        return die("no fields provided — use --name, --price-cents, etc.")
    plan = client_from_config().plan_update(args.plan_id, **fields)
    print(c("✓", "32") + f" plan {args.plan_id} updated")
    if isinstance(plan, dict) and plan.get("name"):
        print(c(f"  name={plan['name']}", "90"))
    return 0


def cmd_plans_archive(args: argparse.Namespace) -> int:
    client_from_config().plan_archive(args.plan_id)
    print(c("✓", "32") + f" plan {args.plan_id} archived")
    return 0


def cmd_tenants_list(args: argparse.Namespace) -> int:
    tenants = client_from_config().tenants()
    rows = [
        [
            t.get("slug", ""),
            t.get("name", ""),
            status_color(t.get("status", "")),
            t.get("plan_key", "") or "",
        ]
        for t in tenants
    ]
    print_table(["SLUG", "NAME", "STATUS", "PLAN"], rows)
    return 0


def _cmd_tenant_action(action: str, args: argparse.Namespace) -> int:
    result = client_from_config().tenant_action(args.slug, action)
    slug = result.get("slug", args.slug) if isinstance(result, dict) else args.slug
    status = result.get("status", "") if isinstance(result, dict) else ""
    past = {"approve": "approved", "reject": "rejected", "suspend": "suspended", "reactivate": "reactivated"}
    print(
        c("✓", "32")
        + f" tenant {slug} {past.get(action, action)}"
        + (f"  status={status_color(status)}" if status else "")
    )
    return 0


def cmd_tenants_approve(args: argparse.Namespace) -> int:
    return _cmd_tenant_action("approve", args)


def cmd_tenants_reject(args: argparse.Namespace) -> int:
    return _cmd_tenant_action("reject", args)


def cmd_tenants_suspend(args: argparse.Namespace) -> int:
    return _cmd_tenant_action("suspend", args)


def cmd_tenants_reactivate(args: argparse.Namespace) -> int:
    return _cmd_tenant_action("reactivate", args)


def cmd_tenants_plan(args: argparse.Namespace) -> int:
    try:
        team = client_from_config().tenant_plan(
            args.slug, args.plan, even_if_over=args.even_if_over
        )
    except TetraError as exc:
        if exc.status == 409:
            return die(f"{exc} To change it anyway, add --even-if-over.")
        raise
    print(c("✓", "32") + f" {team['slug']} is on the plan {team['plan_key']}")
    return 0


def _owner_names(account: dict) -> str:
    return ", ".join(o["email"] for o in account["owners"]) or "no owner yet"


def _print_link(client: TetraClient, path: str) -> None:
    """The panel gives only the path. Its own address is the console's too, unless this is the
    computer it runs on."""
    here = urlsplit(client.base).hostname in {"127.0.0.1", "localhost", "::1"}
    print("  " + c(path if here else client.base + path, "36"))
    print("  It works once, for 14 days, and isn't shown again."
          + (" Put your console's address in front of it." if here else ""))


def _print_owner_link(client: TetraClient, link: dict) -> None:
    if link.get("emailed"):
        print(f"  An invitation is on its way to {link['email']}. You can also send the link yourself:")
    else:
        print(f"  Send this link to {link['email']}:")
    _print_link(client, link["accept_url"])


def cmd_accounts_list(args: argparse.Namespace) -> int:
    print_table(
        ["ACCOUNT", "NAME", "OWNER", "PLAN", "STATE", "PEOPLE", "PROJECTS", "LAST SIGN-IN"],
        [
            [a["slug"], a["name"], _owner_names(a), a["plan_key"], status_color(a["status"]),
             str(a["people"]), str(a["projects"]), _utc_minute(a["last_sign_in"])]
            for a in client_from_config().accounts()
        ],
    )
    return 0


def cmd_accounts_show(args: argparse.Namespace) -> int:
    account = client_from_config().account(args.slug)
    print(c(account["name"], "1") + f"  {account['slug']}  {status_color(account['status'])}")
    print(f"  owner: {_owner_names(account)}")
    use = account["use"]
    parts = []
    for what in ("apps", "domains", "mailboxes"):
        used, limit = use[what], use[f"{what}_limit"]
        text = f"{what} {'unknown' if used is None else used}"
        parts.append(text if limit is None or used is None else f"{text} of {limit}")
    print(f"  plan {account['plan_name'] or 'none'}: " + ", ".join(parts))
    print(c("people", "1"))
    print_table(["NAME", "EMAIL", "ROLE", "SECOND STEP", "LAST SIGN-IN"], [
        [p["name"], p["email"], p["role"], f"second step {'on' if p['second_step'] else 'off'}",
         _utc_minute(p["last_sign_in"])]
        for p in account["team"]
    ])
    if account["invites"]:
        print(c("invited", "1"))
        print_table(["EMAIL", "ROLE", "LINK WORKS"], [
            [i["email"], i["role"], f"until {_utc_minute(i['expires_at'])}"] for i in account["invites"]
        ])
    if account["project_list"]:
        print(c("projects", "1"))
        print_table(["PROJECT", "ADDRESS", "STATE"], [
            [p["name"], p["address"] or "", status_color(p["state"])] for p in account["project_list"]
        ])
    return 0


def cmd_accounts_new(args: argparse.Namespace) -> int:
    client = client_from_config()
    made = client.create_account(args.name, args.owner, args.plan)
    print(c("✓", "32") + f" account {made['account']['slug']} made")
    _print_owner_link(client, made["link"])
    return 0


def cmd_accounts_owner_link(args: argparse.Namespace) -> int:
    client = client_from_config()
    _print_owner_link(client, client.account_owner_link(args.slug, args.email))
    return 0


_MAIL_FIELDS = ("host", "port", "security", "username", "from_address", "from_name", "reply_to", "enabled")


def _print_panel_mail(setup: dict) -> None:
    password = "a password is kept" if setup["has_password"] else "no password"
    if not setup["password_readable"]:
        password = "The password can't be read any more. Type it again: tetra panel-mail set --password"
    print_table(["", ""], [
        ["server", f"{setup['host'] or '(none)'}:{setup['port']} ({setup['security']})"],
        ["user name", setup["username"] or "(none)"],
        ["password", password],
        ["from", f"{setup['from_name']} <{setup['from_address']}>".strip()],
        ["reply-to", setup["reply_to"] or "(none)"],
        ["links lead to", setup["console_url"] or "nowhere: set CONSOLE_URL on the server"],
    ])
    if setup["ready"]:
        print(c("✓", "32") + " Sending is on")
    elif not setup["enabled"]:
        print("Sending is off. Switch it on with: tetra panel-mail set --on")
    else:
        print(c("!", "33") + " Nothing is sent until what is missing above is put right")


def cmd_panel_mail_show(args: argparse.Namespace) -> int:
    _print_panel_mail(client_from_config().panel_mail())
    return 0


def cmd_panel_mail_set(args: argparse.Namespace) -> int:
    client = client_from_config()
    setup = {name: value for name, value in client.panel_mail().items() if name in _MAIL_FIELDS}
    for name in _MAIL_FIELDS:
        if getattr(args, name) is not None:
            setup[name] = getattr(args, name)
    # Never an argument: it would stay in the shell's history.
    setup["password"] = getpass.getpass("SMTP password: ") if args.password else ""
    _print_panel_mail(client.set_panel_mail(setup))
    return 0


def cmd_panel_mail_test(args: argparse.Namespace) -> int:
    result = client_from_config().test_panel_mail()
    if not result["sent"]:
        return die(f"the test message wasn't sent: {result['answer']}")
    print(c("✓", "32") + " a test message is on its way to your address")
    return 0


def cmd_panel_mail_log(args: argparse.Namespace) -> int:
    messages = client_from_config().panel_mail_log()["messages"]
    if not messages:
        print("Nothing was sent yet.")
        return 0
    print_table(["WHEN", "TO", "WHAT", "STATE", "TRIES", "THE SERVER SAID"], [
        [_utc_minute(m["created_at"]), m["to_address"], m["kind"], status_color(m["status"]), str(m["tries"]),
         m["last_error"]]
        for m in messages
    ])
    return 0


def cmd_accounts_cancel_link(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = args.email.strip().lower()
    invites = client.account(args.slug)["invites"]
    invite = next((i for i in invites if i["email"] == wanted), None)
    if invite is None:
        return die(f"there is no link for {wanted} in {args.slug}")
    client.account_cancel_link(args.slug, invite["id"])
    print(c("✓", "32") + f" the link for {wanted} no longer works")
    return 0


IMPORT_BUSY = {"staging", "cutting_over", "rolling_back", "finalizing"}


def _print_import_run(run: dict) -> None:
    print(
        c(run.get("project", ""), "1")
        + f"  {status_color(run.get('state', ''))}  id={run.get('id', '')}"
        + f"  source={run.get('source', '')}:{run.get('source_ref', '')}"
    )
    summary = run.get("summary") or {}
    if summary.get("services"):
        print(f"  services: {', '.join(summary['services'])}")
    if summary.get("stage_exclude"):
        print(f"  left out of the trial copy: {', '.join(summary['stage_exclude'])}")
    for port in summary.get("ports", []):
        print(f"  port {port.get('host_port')} -> {port.get('service')}:{port.get('container_port')}")
    for vol in summary.get("volumes", []):
        print(f"  volume {vol.get('source')} -> {vol.get('target')}")
    for warning in summary.get("warnings", []):
        print(c(f"  ! {warning}", "33"))
    if run.get("error"):
        print(c(f"  error: {run['error']}", "31"))


def _follow_import(client: TetraClient, run_id: str) -> dict:
    shown = 0
    while True:
        run = client.import_run(run_id)
        log = run.get("log", "") or ""
        if len(log) > shown:
            sys.stdout.write(log[shown:])
            sys.stdout.flush()
            shown = len(log)
        if run.get("state") not in IMPORT_BUSY:
            return run
        time.sleep(2)


def cmd_import_list(args: argparse.Namespace) -> int:
    runs = client_from_config().import_runs()
    rows = [
        [r.get("id", "")[:8], r.get("project", ""), status_color(r.get("state", "")),
         f"{r.get('source', '')}:{r.get('source_ref', '')}", r.get("updated_at", "")[:19]]
        for r in runs
    ]
    print_table(["ID", "PROJECT", "STATE", "SOURCE", "UPDATED"], rows)
    return 0


def cmd_import_show(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = _whole_id(args.run_id, "import", client.import_runs)
    run = client.import_run(wanted)
    _print_import_run(run)
    if args.log and run.get("log"):
        print(c("\nLog", "1"))
        print(run["log"])
    return 0


def cmd_import_coolify(args: argparse.Namespace) -> int:
    exclude = None
    if args.stage_exclude is not None:
        exclude = [s.strip() for s in args.stage_exclude.split(",") if s.strip()]
    run = client_from_config().import_coolify(args.app_uuid, args.project, exclude)
    print(c("✓", "32") + " import planned (nothing on the host has changed yet)")
    _print_import_run(run)
    print(c(f"\nNext: tetra import stage {run.get('id', '')} --follow", "90"))
    return 0


def _cmd_import_action(action: str, args: argparse.Namespace) -> int:
    if action != "stage" and not args.yes:
        what = {
            "cutover": "stops the Coolify app and moves live traffic to the engine copy",
            "rollback": "stops the engine copy and restarts the Coolify app",
            "finalize": "removes the stopped Coolify containers; rollback is no longer possible",
        }[action]
        print(f"Refusing to {action} without --yes ({what}).")
        return 1
    client = client_from_config()
    run_id = _whole_id(args.run_id, "import", client.import_runs)
    run = client.import_action(run_id, action)
    print(c("✓", "32") + f" {action} started  id={run.get('id', run_id)}")
    if args.follow:
        run = _follow_import(client, run_id)
        print()
        _print_import_run(run)
        # A failed finalize returns the run to "live" (not "failed"), so judge it by its goal.
        if action == "finalize":
            return 0 if run.get("state") == "finalized" else 1
        return 0 if run.get("state") != "failed" else 1
    return 0


def cmd_import_stage(args: argparse.Namespace) -> int:
    return _cmd_import_action("stage", args)


def cmd_import_cutover(args: argparse.Namespace) -> int:
    return _cmd_import_action("cutover", args)


def cmd_import_rollback(args: argparse.Namespace) -> int:
    return _cmd_import_action("rollback", args)


def cmd_import_finalize(args: argparse.Namespace) -> int:
    return _cmd_import_action("finalize", args)


def _app_rows(apps: list[dict], with_team: bool = False) -> list[list[str]]:
    rows = []
    for a in apps:
        row = [a.get("id", "")[:8], a.get("name", ""), a.get("kind") or a.get("driver", ""),
               f"{a['project']['slug']}/{a['environment']['slug']}", a.get("domain", "") or "—"]
        rows.append(([a["team"]["slug"]] if with_team else []) + row)
    return rows


def cmd_teams(args: argparse.Namespace) -> int:
    client = client_from_config()
    if args.team:
        t = client.team_detail(args.team)
        counts = t.get("counts", {})
        print(f"{c(t.get('name', ''), '1')}  ({t.get('slug', '')})  {status_color(t.get('status', ''))}")
        print(f"  projects {counts.get('projects', 0)} · environments {counts.get('environments', 0)}"
              f" · apps {counts.get('apps', 0)} · members {counts.get('members', 0)}")
        return 0
    print_table(["SLUG", "NAME", "ID"], [[t["slug"], t["name"], t["id"]] for t in client.teams()])
    return 0


def _default_team(client: TetraClient, team: str | None) -> str:
    if team:
        return team
    teams = client.teams()
    if len(teams) != 1:
        raise TetraError("You can see several teams; pass --team <slug>.")
    return teams[0]["slug"]


def _placement(client: TetraClient, args: argparse.Namespace) -> str | None:
    """The environment id for ``--project P [--env E]`` (E defaults to production)."""
    project = getattr(args, "project", None)
    env = getattr(args, "env", None)
    if not project:
        if env:
            raise TetraError("--env needs --project.")
        return None
    team = _default_team(client, getattr(args, "team", None))
    wanted = env or "production"
    for e in client.environments(team, project):
        if wanted in (e["slug"], e["id"]):
            return e["id"]
    raise TetraError(f"Project {project} has no environment '{wanted}'.")


def _environment_id(client: TetraClient, where: str, team: str | None) -> str:
    """The id of ``project/environment``, or of ``project`` alone (its production)."""
    project, _, env = where.partition("/")
    wanted = env or "production"
    for e in client.environments(_default_team(client, team), project):
        if wanted in (e["slug"], e["id"]):
            return e["id"]
    raise TetraError(f"Project {project} has no environment '{wanted}'.")


def _service(client: TetraClient, project: str, env: str, name: str, team: str | None) -> tuple[str, str, str]:
    """A service of the environment by the name the console shows: ``(id, name, kind)``."""
    for row in client.team_apps(_default_team(client, team), project, env):
        if row.get("kind") == "database" and row.get("database_id"):
            db_name = client.db_get(row["database_id"])["name"]
            if name in (db_name, row["database_id"]):
                return row["id"], db_name, "database"
        elif name in (row.get("external_id"), row.get("name")):
            return row["id"], row.get("external_id") or row["name"], "app"
    raise TetraError(f"No service '{name}' in {project}/{env}.")


def cmd_project_move(args: argparse.Namespace) -> int:
    client = client_from_config()
    service_id, name, _ = _service(client, args.project, args.env, args.service, args.team)
    client.move_service(args.project, service_id, _environment_id(client, args.to, args.team), env=args.env)
    print(c("✓", "32") + f" {name} moved to {args.to}")
    return 0


def cmd_project_mail(args: argparse.Namespace) -> int:
    client = client_from_config()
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
    client = client_from_config()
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
    storage = client_from_config().project_storage(args.project)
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
    client = client_from_config()
    project = client.console_project(args.project, args.env)
    print(f"{c(project['name'], '1')}  {project['environment']['name']}")

    def group(title: str, rows: list[tuple[str, str, str]]) -> None:
        if rows:
            print("\n" + c(title, "1"))
        for row in rows:
            print("  " + "  ".join(part for part in row if part))

    for title, kind in (("Apps", "app"), ("Databases", "database")):
        group(title, [
            (s["name"], s["state"], ", ".join(filter(None, (s["detail"], s["address"]))))
            for s in project["services"] if s["kind"] == kind
        ])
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
    client = client_from_config()
    services = client.console_project(args.project, args.env)["services"]
    found = next((s for s in services if s["name"] == args.name), None)
    if found is None:
        raise TetraError(f"No service '{args.name}' in {args.project}/{args.env}.")
    if found["kind"] == "database":
        _print_database(client.db_get(found["ref"]))
        return 0
    app = client.console_app(args.project, found["ref"], args.env)
    service, live = app["service"], app["live"]
    print(f"{c(service['name'], '1')}  {service['state']}")
    print("  " + ", ".join(filter(None, (service["detail"], service["address"]))))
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
        print("  " + "  ".join(filter(None, (part["name"], part["state"], part["image"]))))
    if app["partsNote"]:
        print(f"  {app['partsNote']}")
    return 0


def _state_on_map(service: dict[str, Any]) -> str:
    if service["deploying"]:
        return "deploying"
    if not service["everRan"]:
        return "not live yet"
    if service.get("crashing"):
        return "keeps crashing"
    return "live" if service["kind"] == "app" and service["state"] == "running" else service["state"]


def cmd_project_map(args: argparse.Namespace) -> int:
    """What the map on a project's Overview shows, in words."""
    found = client_from_config().project_map(args.project, args.env)
    names = {s["id"]: s["name"] for s in found["services"]}
    for service in found["services"]:
        what = "app" if service["kind"] == "app" else service["detail"]
        print(f"{c(service['name'], '1')}  {what}, {_state_on_map(service)}")
        for problem in found["problems"]:
            if problem["service"] == service["id"]:
                print(f"    problem: {problem['what']}")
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
    for check in client_from_config().project_security(args.project)["checks"]:
        print(f"{marks[check['state']]} {c(check['title'], '1')}\n    {check['text']}")
        for found in check["found"]:
            print(f"    - {found['name']} {found['detail']}".rstrip())
    return 0


def cmd_project_rm_service(args: argparse.Namespace) -> int:
    client = client_from_config()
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
    client = client_from_config()
    kept = client.console_project(args.project, args.env)["keptData"]
    found = next((k for k in kept if k["name"] == args.name), None)
    if found is None:
        raise TetraError(f"No data of a removed app called {args.name} is kept here.")
    client.delete_kept_data(args.project, found["id"], args.name)
    print(c("✓", "32") + f" the data of {args.name} is deleted")
    return 0


def _add_placement_args(sp: argparse.ArgumentParser) -> None:
    sp.add_argument("--project", help="create it in this project (slug)")
    sp.add_argument("--env", help="environment slug in --project (default: production)")
    sp.add_argument("--team", help="team slug, when you can see several")


def cmd_projects_list(args: argparse.Namespace) -> int:
    client = client_from_config()
    team = _default_team(client, args.team)
    rows = [[p["slug"], p["name"], str(p["environments"]), str(p["apps"])]
            for p in client.team_projects(team)]
    print_table(["SLUG", "NAME", "ENVS", "APPS"], rows)
    return 0


def cmd_projects_create(args: argparse.Namespace) -> int:
    client = client_from_config()
    p = client.create_team_project(_default_team(client, args.team), args.name, args.slug)
    print(c("✓", "32") + f" project {p['slug']} created (with a production environment)")
    return 0


def cmd_projects_rename(args: argparse.Namespace) -> int:
    client = client_from_config()
    client.rename_team_project(_default_team(client, args.team), args.project, args.name)
    print(c("✓", "32") + f" project {args.project} renamed to {args.name}")
    return 0


def cmd_projects_delete(args: argparse.Namespace) -> int:
    if not args.yes:
        print(f"Refusing to delete project {args.project} without --yes.")
        return 1
    client = client_from_config()
    client.delete_team_project(_default_team(client, args.team), args.project)
    print(c("✓", "32") + f" project {args.project} deleted")
    return 0


def cmd_envs_list(args: argparse.Namespace) -> int:
    client = client_from_config()
    envs = client.environments(_default_team(client, args.team), args.project)
    print_table(["SLUG", "NAME", "KIND", "APPS", "ID"],
                [[e["slug"], e["name"], e["kind"], str(e["apps"]), e["id"]] for e in envs])
    return 0


def cmd_envs_create(args: argparse.Namespace) -> int:
    client = client_from_config()
    e = client.create_environment(
        _default_team(client, args.team), args.project, args.name, args.kind, args.slug
    )
    print(c("✓", "32") + f" environment {e['slug']} ({e['kind']}) created  id={e['id']}")
    return 0


def cmd_envs_delete(args: argparse.Namespace) -> int:
    if not args.yes:
        print(f"Refusing to delete environment {args.environment} without --yes.")
        return 1
    client = client_from_config()
    client.delete_environment(_default_team(client, args.team), args.project, args.environment)
    print(c("✓", "32") + f" environment {args.environment} deleted")
    return 0


def cmd_workspace_apps(args: argparse.Namespace) -> int:
    client = client_from_config()
    headers = ["ID", "NAME", "KIND", "PROJECT/ENV", "DOMAIN"]
    if args.all:
        print_table(["TEAM", *headers], _app_rows(client.platform_apps(), with_team=True))
        return 0
    apps = client.team_apps(_default_team(client, args.team), args.project, args.environment)
    print_table(headers, _app_rows(apps))
    return 0


def cmd_workspace_move(args: argparse.Namespace) -> int:
    client = client_from_config()
    team = _default_team(client, args.team)
    app_id = _whole_id(args.app_id, "service", lambda: client.team_apps(team))
    a = client.move_app(team, app_id, args.environment_id)
    print(c("✓", "32") + f" {a['name']} is now in {a['project']['slug']}/{a['environment']['slug']}")
    return 0


def cmd_admin_overview(args: argparse.Namespace) -> int:
    data = client_from_config().admin_overview()
    ts = data.get("tenant_status", {})
    tot = data.get("totals", {})
    res = data.get("committed_resources", {})
    print(
        c("Tenants", "1")
        + f"  total={ts.get('total')}  active={ts.get('active')}  pending={ts.get('pending')}"
        f"  suspended={ts.get('suspended')}  rejected={ts.get('rejected')}"
    )
    print(
        c("Totals", "1")
        + f"  admins={tot.get('admins')}  apps={tot.get('apps')}"
        f"  databases={tot.get('databases')}  plans={tot.get('plans')}"
    )
    print(
        c("Committed", "1")
        + f"  cpu={res.get('cpu_millicores')}m  mem={res.get('mem_mb')}MB  disk={res.get('disk_mb')}MB"
    )

    pending = data.get("pending_tenants", [])
    if pending:
        print(c("\nPending approval", "33"))
        rows = [[t.get("slug", ""), t.get("name", ""), t.get("plan_key", "") or ""] for t in pending]
        print_table(["SLUG", "NAME", "PLAN"], rows)

    events = data.get("recent_events", [])
    if events:
        print(c("\nRecent activity", "1"))
        rows = [
            [
                (e.get("created_at", "") or "")[:19],
                e.get("action", ""),
                e.get("actor_email", ""),
                e.get("target", ""),
            ]
            for e in events
        ]
        print_table(["WHEN", "ACTION", "ACTOR", "TARGET"], rows)
    return 0


def _print_measured(use: dict) -> None:
    def size(n: int | None, none: str = "-") -> str:
        return none if n is None else _size(n)

    def cpu(n: int | None, none: str = "-") -> str:
        return none if n is None else f"{n / 1000:.2f}"

    memory, disk, ai = use["memory"], use["disk"], use["ai"]["total"]
    most = f" ({_size(memory['most'])} at most)" if memory["most"] is not None else ""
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
    client = client_from_config()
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
    client = client_from_config()
    start = client.deploy_git(
        args.git_url, name=args.name, ref=args.ref, port=args.port,
        environment_id=_placement(client, args),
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
    rows = client_from_config().native_deploys(project=args.app, limit=args.limit)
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


def cmd_mcp_serve(args: argparse.Namespace) -> int:
    from tetra_cli.mcp import serve_stdio

    serve_stdio(client_from_config(), allow_writes=args.allow_writes)
    return 0


def cmd_mcp_keys(args: argparse.Namespace) -> int:
    data = client_from_config().ai_apps()
    print(f"address  {c(data.get('address', ''), '36')}")
    keys = data.get("keys") or []
    if not keys:
        print(c("no AI apps connected", "90"))
    for key in keys:
        used = f"used {key['lastUsedAt'][:10]}" if key.get("lastUsedAt") else "never used"
        may = c("may change", "33") if key.get("changes") else "only looks"
        until = (key.get("expiresAt") or "")[:10]
        facts = ", ".join(filter(None, [key.get("host"), used, f"until {until}"]))
        print(f"{c(key.get('name', ''), '1;36')}  {may}  {c(facts, '90')}")
    return 0


def cmd_mcp_connect(args: argparse.Namespace) -> int:
    made = client_from_config().ai_app_connect(
        args.name, changes=args.allow_changes, days=args.days
    )
    print(c("✓", "32") + f" made a key for {made['name']}")
    print(f"  address  {c(made['address'], '36')}")
    print(f"  key      {c(made['secret'], '1;36')}")
    print(c("  save the key now: it is shown only once, and works only at this address", "1;33"))
    return 0


def cmd_mcp_disconnect(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = args.name.casefold()
    keys = client.ai_apps().get("keys") or []
    found = next((key for key in keys if key["name"].casefold() == wanted), None)
    if found is None:
        return die(f"no AI app called {args.name}. See them with: tetra mcp keys")
    client.ai_app_disconnect(found["id"])
    print(c("✓", "32") + f" {found['name']} is disconnected")
    return 0


def _print_diagnosis(d: dict) -> None:
    tint = {"high": "32", "medium": "33", "low": "90"}.get(d.get("confidence", ""), "90")
    print(c(f"◆ {d.get('summary', '')}", "1;36"))
    print(f"  category:   {d.get('category', '')}"
          f"   confidence: {c(d.get('confidence', ''), tint)}"
          f"   via {d.get('source', '')}")
    causes = d.get("likely_causes") or []
    if causes:
        print(c("  likely causes:", "1"))
        for cause in causes:
            print(f"    • {cause}")
    fixes = d.get("suggested_fixes") or []
    if fixes:
        print(c("  suggested fixes:", "1;32"))
        for fix in fixes:
            print(f"    → {fix}")


def cmd_ai_explain(args: argparse.Namespace) -> int:
    d = client_from_config().explain_deployment(args.deployment_id)
    if not isinstance(d, dict):
        return die("could not fetch diagnosis")
    _print_diagnosis(d)
    return 0


def cmd_ai_explain_error(args: argparse.Namespace) -> int:
    d = client_from_config().explain_error(args.project, args.issue_id)
    if not isinstance(d, dict):
        return die("could not fetch diagnosis")
    if d.get("title"):
        culprit = f"  ({d['culprit']})" if d.get("culprit") else ""
        print(c(f"⚠ {d['title']}", "1;33") + culprit)
    _print_diagnosis(d)
    return 0


def cmd_deploys_redeploy(args: argparse.Namespace) -> int:
    client = client_from_config()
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
    client = client_from_config()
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
    key = client_from_config().repository_key(args.repository)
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
    key = client_from_config().make_repository_key(args.repository)
    _print_key_to_paste(key)
    if key.get("in_use"):
        print("  It takes the old one's place when a check passes with it.")
    print(f"\nThen: tetra deploys key check {args.repository}")
    return 0


def cmd_deploys_key_check(args: argparse.Namespace) -> int:
    found = client_from_config().check_repository(args.repository)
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
    client_from_config().remove_repository_key(args.repository)
    print(c("✓", "32") + " removed. Remove it at the Git host too.")
    return 0


def cmd_deploys_key_accept_host(args: argparse.Namespace) -> int:
    client_from_config().accept_git_host(args.repository, args.fingerprint)
    print(c("✓", "32") + " this is the Git host from now on")
    return 0


def cmd_deploys_rollback(args: argparse.Namespace) -> int:
    result = client_from_config().rollback_deploy(args.deployment_id)
    new_id = result.get("deployment_id", "") if isinstance(result, dict) else ""
    if not new_id:
        return die("rollback did not start")
    print(c("✓", "32") + f" rollback started (deployment {new_id})")
    return 0


def cmd_deploys_cancel(args: argparse.Namespace) -> int:
    result = client_from_config().cancel_deploy(args.deployment_id)
    status = result.get("status", "") if isinstance(result, dict) else ""
    if status != "cancelled":
        print(c("…", "33") + f" cancel requested; deployment is {status or 'unknown'}")
        return 0
    print(c("✓", "32") + f" cancelled deployment {args.deployment_id[:8]}")
    return 0


def cmd_deploys_env_list(args: argparse.Namespace) -> int:
    rows = client_from_config().deploy_env(args.project)
    if not isinstance(rows, list) or not rows:
        print(c("no environment variables", "90"))
        return 0
    for row in rows:
        lock = c(" 🔒", "33") if row.get("is_secret") else ""
        refs = row.get("references") or []
        arrow = c("  → " + ", ".join(refs), "90") if refs else ""
        print(f"{c(row.get('key', ''), '1;36')}={row.get('value', '')}{lock}{arrow}")
    return 0


def cmd_deploys_env_refs(args: argparse.Namespace) -> int:
    targets = client_from_config().deploy_references(args.project)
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
    client_from_config().deploy_env_set(
        args.project, args.key, args.value, is_secret=args.secret, is_build_time=args.build_time
    )
    print(c("✓", "32") + f" set {args.key}" + (c(" (secret)", "90") if args.secret else ""))
    return 0


def cmd_deploys_env_rm(args: argparse.Namespace) -> int:
    client_from_config().deploy_env_rm(args.project, args.key)
    print(c("✓", "32") + f" removed {args.key}")
    return 0


def cmd_tokens_list(args: argparse.Namespace) -> int:
    rows = client_from_config().list_tokens()
    if not isinstance(rows, list) or not rows:
        print(c("no API tokens", "90"))
        return 0
    for row in rows:
        used = row.get("last_used_at") or "never used"
        exp = f"  expires {row['expires_at']}" if row.get("expires_at") else ""
        scope = row.get("scope", "full")
        scope_tag = c(" [read-only]", "33") if scope == "read" else ""
        print(
            f"{c(str(row.get('id', ''))[:8], '1;36')}  {c(row.get('prefix', ''), '90')}  "
            f"{row.get('name', '')}{scope_tag}  (last used {used}){exp}"
        )
    return 0


def cmd_tokens_create(args: argparse.Namespace) -> int:
    result = client_from_config().create_token(
        args.name, read_only=args.read_only, expires_in_days=args.expires_in_days
    )
    secret = result.get("token", "") if isinstance(result, dict) else ""
    if not secret:
        return die("token was not created")
    print(c("✓", "32") + f" created token '{args.name}'")
    print(c("  save this now — it is shown only once:", "1;33"))
    print(f"  {c(secret, '1;36')}")
    return 0


def cmd_tokens_revoke(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = _whole_id(args.token_id, "token", client.list_tokens)
    client.revoke_token(wanted)
    print(c("✓", "32") + f" revoked token {args.token_id[:8]}")
    return 0


def cmd_2fa_status(args: argparse.Namespace) -> int:
    status = client_from_config().two_factor_status()
    if status.get("enabled"):
        left = status.get("backup_codes_remaining", 0)
        print(c("✓ two-factor authentication is ENABLED", "32") + c(f"  ({left} backup codes left)", "90"))
    else:
        print(c("two-factor authentication is disabled", "90"))
    return 0


def cmd_2fa_enable(args: argparse.Namespace) -> int:
    client = client_from_config()
    setup = client.two_factor_setup()
    print("Scan this URI in your authenticator app (or enter the secret manually):")
    print(f"  {c(setup.get('otpauth_uri', ''), '1;36')}")
    print(c(f"  secret: {setup.get('secret', '')}", "90"))
    code = args.code or input("Enter the 6-digit code to confirm: ").strip()
    result = client.two_factor_enable(code)
    codes = result.get("backup_codes", []) if isinstance(result, dict) else []
    print(c("\n✓ two-factor authentication enabled", "32"))
    print(c("  save these one-time backup codes now — they are shown only once:", "1;33"))
    for code_line in codes:
        print(f"    {c(code_line, '1;36')}")
    return 0


def cmd_2fa_disable(args: argparse.Namespace) -> int:
    password = args.password or getpass.getpass("Account password: ")
    client_from_config().two_factor_disable(password)
    print(c("✓", "32") + " two-factor authentication disabled")
    return 0


def cmd_notifications_list(args: argparse.Namespace) -> int:
    rows = client_from_config().list_notifications()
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
    result = client_from_config().create_notification(args.name, args.url, args.events)
    secret = result.get("secret", "") if isinstance(result, dict) else ""
    print(c("✓", "32") + f" created notification channel '{args.name}'")
    if secret:
        print(c("  signing secret (shown once — configure it on your receiver to verify signatures):", "1;33"))
        print(f"  {c(secret, '1;36')}")
    return 0


def cmd_notifications_rm(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = _whole_id(args.channel_id, "channel", client.list_notifications)
    client.delete_notification(wanted)
    print(c("✓", "32") + f" deleted channel {args.channel_id[:8]}")
    return 0


def cmd_notifications_test(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = _whole_id(args.channel_id, "channel", client.list_notifications)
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
    rows = client_from_config().list_monitors()
    rows = _in_project(rows if isinstance(rows, list) else [], args.project)
    if not rows:
        print(c("no uptime monitors" + (f" in {args.project}" if args.project else ""), "90"))
        return 0
    for row in rows:
        latency = f"{row.get('last_latency_ms', 0)}ms" if row.get("last_checked_at") else "—"
        print(
            f"{c(str(row.get('id', ''))[:8], '1;36')}  {_uptime_dot(row.get('status', ''))}  "
            f"{row.get('name', '')}  {c(row.get('url', ''), '90')}  ({latency})"
            f"{_project_note(row)}"
        )
    return 0


def cmd_monitors_create(args: argparse.Namespace) -> int:
    result = client_from_config().create_monitor(args.name, args.url, project=args.project)
    mid = result.get("id", "") if isinstance(result, dict) else ""
    where = f" in {args.project}" if args.project else ""
    print(c("✓", "32") + f" created monitor '{args.name}' ({mid[:8]}){where}")
    return 0


def cmd_monitors_move(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = _whole_id(args.monitor_id, "monitor", client.list_monitors)
    result = client.move_monitor(wanted, args.project)
    name = result.get("name", args.monitor_id) if isinstance(result, dict) else args.monitor_id
    print(c("✓", "32") + f" monitor '{name}' is now in {args.project}")
    return 0


def cmd_monitors_rm(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = _whole_id(args.monitor_id, "monitor", client.list_monitors)
    client.delete_monitor(wanted)
    print(c("✓", "32") + f" deleted monitor {args.monitor_id[:8]}")
    return 0


def cmd_monitors_check(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = _whole_id(args.monitor_id, "monitor", client.list_monitors)
    result = client.check_monitor(wanted)
    status = result.get("status", "") if isinstance(result, dict) else ""
    detail = result.get("last_detail", "") if isinstance(result, dict) else ""
    print(f"{_uptime_dot(status)}  {c(detail, '90')}")
    return 0 if status == "up" else 1


def cmd_infra_list(args: argparse.Namespace) -> int:
    rows = client_from_config().infra_servers()
    if not isinstance(rows, list) or not rows:
        print(c("no infra servers (or Hetzner not configured)", "90"))
        return 0
    for s in rows:
        state = c(s.get("status", ""), "32" if s.get("status") == "running" else "33")
        print(f"{c(str(s.get('id', '')), '1;36')}  {s.get('name', '')}  {s.get('server_type', '')}@{s.get('location', '')}  {s.get('ipv4', '')}  [{state}]")
    return 0


def cmd_infra_provision(args: argparse.Namespace) -> int:
    role = getattr(args, "role", "docker") or "docker"
    result = client_from_config().infra_provision(
        args.name, server_type=args.type or "", image=args.image or "",
        location=args.location or "", role=role,
        mail_hostname=getattr(args, "mail_hostname", "") or "",
    )
    server = result.get("server", {}) if isinstance(result, dict) else {}
    print(c("✓ server provisioning", "1;32") + f"  {server.get('name', '')} (id {server.get('id', '')})  {server.get('ipv4', '')}")
    bootstrap = "Mailcow" if role == "mail" else "Docker"
    print(f"  create action: {result.get('action_status', '')}  ({bootstrap} bootstrap continues via cloud-init)")
    if role == "mail":
        print(c("  mailcow install runs ~15 min; then set DNS/rDNS, create an API key in the Mailcow UI,", "90"))
        print(c("  and set MAILCOW_URL / MAILCOW_API_KEY / MAIL_HOSTNAME to activate the mail surface.", "90"))
    if result.get("root_password"):
        print(c(f"  root password: {result['root_password']}  (shown once — store it now)", "33"))
    return 0


def cmd_infra_rm(args: argparse.Namespace) -> int:
    client_from_config().infra_destroy(args.server_id)
    print(c("✓", "32") + f" server {args.server_id} deleted (billing stops)")
    return 0


def cmd_domains_list(args: argparse.Namespace) -> int:
    client = client_from_config()
    rows = client.domains(getattr(args, "project", None))
    if not isinstance(rows, list) or not rows:
        print(c("no custom domains", "90"))
        return 0
    if client.domains_routing().get("works") is False:
        print(c("! Visitors can't reach apps on this server right now.", "33"))
    for d in rows:
        print(f"{c(d.get('id', '')[:8], '1;36')}  {_address_line(d)}")
    return 0


def _address_line(d: dict) -> str:
    state = d.get("state") or d.get("status", "")
    line = f"{d.get('hostname', '')}  → {d.get('project', '')}  [{c(state, '32' if state == 'live' else '33')}]"
    return f"{line}  {d['reason']}" if d.get("reason") else line


def _find_domain(client: TetraClient, wanted: str) -> str:
    """The id of an address, from the address itself, its id, or the start of it."""
    name = wanted.strip().lower().rstrip(".")
    domains = client.domains()
    for d in domains:
        if name in (d.get("hostname"), d.get("id")):
            return d["id"]
    if len(name) >= 8 and any(d.get("id", "").startswith(name) for d in domains):
        return _only_id(domains, name, "domain")
    raise TetraError(f"No domain '{wanted}'. See: tetra domains list")


def cmd_domains_check(args: argparse.Namespace) -> int:
    client = client_from_config()
    print(_address_line(client.domain_verify(_find_domain(client, args.hostname))))
    return 0


def cmd_domains_overview(args: argparse.Namespace) -> int:
    data = client_from_config().domains_overview()
    _say_not_connected(data)
    domains = data.get("domains", [])
    if getattr(args, "json", False):
        print(json.dumps(domains, indent=2))
        return 0
    if not domains:
        print(c("no domains", "90"))
        return 0
    rows = []
    for d in domains:
        mail = d.get("mail") or []
        hosts = d.get("hostnames") or []
        rows.append([
            d.get("name", ""),
            "yes" if d.get("zone") else "-",
            f"{sum(m.get('mailboxes', 0) for m in mail)} mailboxes" if mail else "-",
            ", ".join(h.get("hostname", "") for h in hosts) or "-",
        ])
    print_table(["DOMAIN", "DNS", "MAIL", "HOSTNAMES"], rows)
    return 0


def cmd_domains_add(args: argparse.Namespace) -> int:
    d = client_from_config().domain_add(args.project, args.hostname)
    print(c("✓ domain claimed", "1;32") + f"  {d.get('hostname', '')}")
    print(f"Publish these DNS records, then run: tetra domains check {d.get('hostname', '')}")
    print(f"  TXT   {d.get('txt_name', '')}  \"{d.get('txt_value', '')}\"")
    print(f"  CNAME {d.get('hostname', '')}  →  {d.get('cname_target', '')}")
    return 0


def cmd_domains_verify(args: argparse.Namespace) -> int:
    client = client_from_config()
    d = client.domain_verify(_find_domain(client, args.domain_id))
    print(c("✓ verified", "1;32") + f"  {_address_line(d)}")
    return 0


def cmd_domains_rm(args: argparse.Namespace) -> int:
    client = client_from_config()
    gone = client.domain_rm(_find_domain(client, args.domain_id))
    print(c("✓", "32") + f" {gone.get('message') or 'removed domain'}")
    return 0


def cmd_deploys_hook_create(args: argparse.Namespace) -> int:
    result = client_from_config().create_deploy_hook(
        args.project, args.git_url, ref=args.ref, port=args.port,
        previews=not args.no_previews,
    )
    print(c("✓ webhook created", "1;32"))
    print(f"  URL:    {result.get('url', '')}")
    print(f"  Secret: {result.get('secret', '')}" + c("  (shown once — add to GitHub)", "90"))
    return 0


def cmd_deploys_hook_list(args: argparse.Namespace) -> int:
    rows = client_from_config().deploy_hooks()
    if not isinstance(rows, list) or not rows:
        print(c("no webhooks", "90"))
        return 0
    for hook in rows:
        state = c("on", "32") if hook.get("enabled") else c("off", "31")
        print(f"{c(hook.get('id', '')[:8], '1;36')}  {hook.get('project', '')}  @{hook.get('ref', '')}  [{state}]  {c(hook.get('git_url', ''), '90')}")
    return 0


def cmd_deploys_hook_rm(args: argparse.Namespace) -> int:
    client = client_from_config()
    wanted = _whole_id(args.hook_id, "webhook", client.deploy_hooks)
    client.delete_deploy_hook(wanted)
    print(c("✓", "32") + " removed webhook")
    return 0


def cmd_previews_list(args: argparse.Namespace) -> int:
    rows = client_from_config().previews(project=args.project)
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
    client = client_from_config()
    wanted = _whole_id(args.preview_id, "preview", client.previews)
    client.delete_preview(wanted)
    print(c("✓", "32") + " preview torn down")
    return 0


# ── mail ──────────────────────────────────────────────────────────────────

def cmd_mail(args: argparse.Namespace) -> int:
    data = client_from_config().mail(refresh=getattr(args, "refresh", False))
    for provider in data.get("providers", []):
        print(f"{provider.get('name')}: {provider.get('status')} — {provider.get('detail')}")
    domains = data.get("domains", [])
    if domains:
        print(c("\nDomains", "1"))
        for domain in domains:
            state = "" if domain.get("active") else c(" (inactive)", "90")
            print(f"  {domain.get('domain_name')}{state}")
    mailboxes = data.get("mailboxes", [])
    if mailboxes:
        print(c("\nMailboxes", "1"))
        for mailbox in mailboxes:
            pct = int(mailbox.get("percent_used") or 0)
            used = _fmt_bytes(mailbox.get("quota_used_bytes"))
            total = _fmt_bytes(mailbox.get("quota_bytes"))
            colour = "31" if pct >= 90 else "33" if pct >= 75 else "90"
            usage = c(f"{used}/{total} ({pct}%)", colour)
            state = "" if mailbox.get("active") else c(" (inactive)", "90")
            print(f"  {mailbox.get('username')}  {mailbox.get('name', '')}{state}  {usage}")
    return 0


def _fmt_bytes(value: Any) -> str:
    n = float(value or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"


def _print_mail_dns_report(body: dict) -> None:
    if body.get("dkim_txt"):
        print(c("\nDKIM record", "1"))
        print(f"  {body['dkim_name']}  TXT")
        print(c(f"  {body['dkim_txt']}", "90"))
    records = body.get("dns_records", [])
    if records:
        print(c("\nDNS automation", "1"))
        for rec in records:
            mark = {"created": c("✓", "32"), "failed": c("✗", "31")}.get(
                rec.get("status"), c("→", "90")
            )
            detail = f"  {c(rec.get('detail', ''), '90')}" if rec.get("detail") else ""
            print(
                f"  {mark} {rec.get('record_type')} {rec.get('name')}"
                f" [{rec.get('status')}]{detail}"
            )


def cmd_mail_domain_add(args: argparse.Namespace) -> int:
    body = client_from_config().create_mail_domain(
        args.domain, description=args.description, quota_mb=args.quota_mb, project=args.project
    )
    print(c("✓", "32") + f" mail domain {body.get('domain')} created")
    if body.get("relay_assigned"):
        print(c("✓", "32") + " outbound relay assigned (platform ESP)")
    _print_mail_dns_report(body)
    return 0


def cmd_mail_domain_rm(args: argparse.Namespace) -> int:
    if not args.yes:
        print("Refusing to delete without --yes (mail to the domain is then refused; delete its mailboxes first).")
        return 1
    result = client_from_config().delete_mail_domain(args.domain)
    print(c("✓", "32") + f" {result.get('message', 'domain deleted')}")
    return 0


def _print_made_password(address: str, answer: Any) -> None:
    """Prints a password the panel made, the one time it is given. It is never saved."""
    password = (answer or {}).get("password") if isinstance(answer, dict) else ""
    if password:
        print(f"  password of {address}: {c(password, '1')}")
        print(c("  It isn't shown again. Keep it somewhere safe now.", "90"))


def cmd_mail_mailbox_add(args: argparse.Namespace) -> int:
    password = "" if args.make_password else getpass.getpass("Mailbox password: ")
    answer = client_from_config().create_mailbox(
        args.local_part, args.domain, password=password, name=args.name, quota_mb=args.quota_mb
    )
    address = f"{args.local_part}@{args.domain}"
    print(c("✓", "32") + f" mailbox {address} created")
    _print_made_password(address, answer)
    return 0


def cmd_mail_mailbox_rm(args: argparse.Namespace) -> int:
    if not args.yes:
        print("Refusing to delete without --yes.")
        return 1
    client_from_config().delete_mailbox(args.username)
    print(c("✓", "32") + f" mailbox {args.username} deleted")
    return 0


def cmd_mail_mailbox_edit(args: argparse.Namespace) -> int:
    active = None
    if args.activate:
        active = True
    elif args.deactivate:
        active = False
    password = None
    if args.new_password:
        password = ""
    elif args.reset_password:
        password = getpass.getpass("New mailbox password: ")
    result = client_from_config().edit_mailbox(
        args.username, quota_mb=args.quota_mb, name=args.name, active=active, password=password
    )
    print(c("✓", "32") + f" {result.get('message', 'mailbox updated')}")
    _print_made_password(args.username, result)
    return 0


def cmd_mail_backups(args: argparse.Namespace) -> int:
    client = client_from_config()
    if args.deleted:
        gone = client.mail_domain_backups(args.deleted)["deleted"]
        if not gone:
            print(f"no deleted mailbox of {args.deleted} is in a backup")
            return 0
        print_table(["ADDRESS", "LAST BACKUP (UTC)"], [[g["address"], _utc_minute(g["last_at"])] for g in gone])
        return 0
    if not args.address:
        return die("say which mailbox, or --deleted DOMAIN")
    seen = client.mailbox_backups(args.address)
    if not seen["backups"]:
        print(f"{args.address} isn't backed up yet" if seen["ready"] else "mail isn't backed up yet")
    else:
        print_table(
            ["ID", "MADE (UTC)", "MESSAGES", "SIZE", "HERE", "OFF THE SERVER"],
            [[b["id"][:8], _utc_minute(b["created_at"]), str(b["messages"]), _size(b["bytes"]),
              "yes" if b["here"] else "no", "yes" if b["away"] else "no"] for b in seen["backups"]],
        )
    if seen["restores"]:
        print(c("\nBrought back", "1"))
        print_table(
            ["FROM (UTC)", "FOLDER", "STATUS", "MESSAGES", "NOTE"],
            [[_utc_minute(r["backup_at"]) if r["backup_at"] else "backup deleted", r["folder"], status_color(r["status"]),
              str(r["messages"]) if r["messages"] is not None else "not known" if r["status"] == "ok" else "",
              r["error"]] for r in seen["restores"]],
        )
    return 0


def cmd_mail_restore(args: argparse.Namespace) -> int:
    client = client_from_config()
    backups = client.mailbox_backups(args.address)["backups"]
    backup_id = _only_id(backups, args.backup, "backup")
    made = next(b["created_at"] for b in backups if b["id"] == backup_id)
    print(
        f"This puts the mail of {args.address} from {_utc_minute(made)} UTC into a new folder.\n"
        "Nothing that is in the mailbox now changes. One that was deleted is made again."
    )
    if not args.yes:
        if not sys.stdin.isatty():
            return die("add --yes to go on")
        if input("Go on? [y/N] ").strip().lower() not in ("y", "yes"):
            return 1
    answer = client.restore_mailbox(args.address, backup_id)
    print(c("✓", "32") + f" it has begun; see how it goes, and in which folder, with: tetra mail backups {args.address}")
    _print_made_password(args.address, answer)
    if answer.get("note"):
        print(f"  {answer['note']}")
    return 0


def _usage_line(u: dict) -> str:
    if u.get("unlimited"):
        return "No limit on mailboxes or mail storage."
    gb = lambda mb: f"{round((mb or 0) / 1024, 1):g}"  # noqa: E731
    return (
        f"{u.get('mailboxes_used', 0)} of {u.get('mailboxes_limit', 0)} mailboxes, "
        f"{gb(u.get('storage_mb_used'))} of {gb(u.get('storage_mb_limit'))} GB given to mailboxes"
    )


def _print_records(records: list[dict]) -> None:
    colours = {"ok": "32", "missing": "31", "different": "33", "unknown": "90"}
    for r in records:
        state = r.get("state", "")
        print(f"  {r.get('type')} {r.get('name')}  {c(state, colours.get(state, '90'))}")
        if state != "ok":
            print(c(f"    wanted: {r.get('wanted')}", "90"))
            if r.get("found"):
                print(c(f"    found:  {', '.join(r['found'])}", "90"))


def cmd_mail_show(args: argparse.Namespace) -> int:
    d = client_from_config().mail_domain(args.domain)
    print(c(d.get("domain", args.domain), "1") + ("" if d.get("active") else c(" (inactive)", "90")))
    print(_usage_line(d.get("usage") or {}))
    print(c("\nMailboxes", "1"))
    for m in d.get("mailboxes", []):
        pct = int(m.get("percent_used") or 0)
        colour = "31" if pct >= 90 else "33" if pct >= 75 else "90"
        print(f"  {m.get('username')}  {m.get('name', '')}  "
              + c(f"{_fmt_bytes(m.get('quota_used_bytes'))}/{_fmt_bytes(m.get('quota_bytes'))} ({pct}%)", colour))
    if d.get("aliases"):
        print(c("\nAliases", "1"))
        for a in d["aliases"]:
            print(f"  [{a.get('id')}] {a.get('address')} → {a.get('goto')}")
    print(c("\nDNS records", "1"))
    _print_records(d.get("records", []))
    settings = d.get("client_settings")
    if d.get("webmail_url") or settings:
        print(c("\nFor people", "1"))
        if d.get("webmail_url"):
            print(f"  webmail  {d['webmail_url']}")
        if settings:
            print(f"  IMAP     {settings.get('imap_host')}:{settings.get('imap_port')}")
            ports = "/".join(str(p) for p in settings.get("smtp_ports", []))
            print(f"  SMTP     {settings.get('smtp_host')}:{ports}")
    return 0


def cmd_mail_records(args: argparse.Namespace) -> int:
    client = client_from_config()
    if args.fix:
        _print_mail_dns_report(client.add_mail_records(args.domain))
        return 0
    _print_records(client.mail_domain(args.domain).get("records", []))
    return 0


def cmd_mail_usage(args: argparse.Namespace) -> int:
    print(_usage_line(client_from_config().mail_usage()))
    return 0


def cmd_mail_apppw_list(args: argparse.Namespace) -> int:
    items = client_from_config().list_app_passwords(args.username)
    if not items:
        print("No app passwords.")
        return 0
    for item in items:
        state = "" if item.get("active") else c(" (inactive)", "90")
        print(f"  [{item.get('id')}] {item.get('name')}{state}")
    return 0


def cmd_mail_apppw_add(args: argparse.Namespace) -> int:
    body = client_from_config().create_app_password(args.username, app_name=args.name)
    print(c("✓", "32") + f" app password '{body.get('app_name')}' created")
    print(c("  Shown once — store it now:", "1"))
    print(c(f"  {body.get('password')}", "36"))
    return 0


def cmd_mail_apppw_rm(args: argparse.Namespace) -> int:
    if not args.yes:
        print("Refusing to delete without --yes.")
        return 1
    client_from_config().delete_app_password(args.username, args.app_passwd_id)
    print(c("✓", "32") + f" app password {args.app_passwd_id} deleted")
    return 0


def cmd_mail_quarantine(args: argparse.Namespace) -> int:
    items = client_from_config().mail_quarantine(getattr(args, "domain", None))
    if not items:
        print("Quarantine is empty.")
        return 0
    for item in items:
        subject = item.get("subject", "")
        score = item.get("score", 0)
        print(
            f"  [{item.get('id')}] {item.get('sender')} → {item.get('rcpt')}"
            f"  {c(subject, '1')}  {c(f'score {score}', '90')}"
        )
    return 0


def cmd_mail_quarantine_release(args: argparse.Namespace) -> int:
    client_from_config().quarantine_action(args.ids, action="release")
    print(c("✓", "32") + f" released {len(args.ids)} item(s)")
    return 0


def cmd_mail_quarantine_rm(args: argparse.Namespace) -> int:
    if not args.yes:
        print("Refusing to delete without --yes.")
        return 1
    client_from_config().quarantine_delete(args.ids)
    print(c("✓", "32") + f" deleted {len(args.ids)} item(s)")
    return 0


def cmd_mail_aliases(args: argparse.Namespace) -> int:
    aliases = client_from_config().mail_aliases(refresh=getattr(args, "refresh", False))
    if not aliases:
        print("No aliases.")
        return 0
    for alias in aliases:
        state = "" if alias.get("active") else c(" (inactive)", "90")
        print(f"  [{alias.get('id')}] {alias.get('address')} → {alias.get('goto')}{state}")
    return 0


def cmd_mail_alias_add(args: argparse.Namespace) -> int:
    client_from_config().create_mail_alias(args.address, args.goto)
    print(c("✓", "32") + f" alias {args.address} → {args.goto}")
    return 0


def cmd_mail_alias_rm(args: argparse.Namespace) -> int:
    if not args.yes:
        print("Refusing to delete without --yes.")
        return 1
    client_from_config().delete_mail_alias(args.alias_id)
    print(c("✓", "32") + f" alias {args.alias_id} deleted")
    return 0


def cmd_mail_dkim(args: argparse.Namespace) -> int:
    body = client_from_config().mail_dkim(args.domain)
    if not body.get("dkim_txt"):
        print("No DKIM key published for this domain yet.")
        return 1
    print(f"{body['dkim_name']}  TXT")
    print(body["dkim_txt"])
    return 0


def cmd_mail_relayhost_list(args: argparse.Namespace) -> int:
    hosts = client_from_config().list_mail_relayhosts()
    if not hosts:
        print("No relayhosts.")
        return 0
    for host in hosts:
        state = "" if host.get("active") else c(" (inactive)", "90")
        used = f"  → {host['used_by_domains']}" if host.get("used_by_domains") else ""
        print(f"  [{host.get('id')}] {host.get('hostname')} as {host.get('username')}{state}{used}")
    return 0


def cmd_mail_relayhost_add(args: argparse.Namespace) -> int:
    password = getpass.getpass("ESP/SMTP password: ")
    body = client_from_config().create_mail_relayhost(args.hostname, args.username, password)
    rid = body.get("relayhost_id", 0)
    print(c("✓", "32") + (f" relayhost created (id {rid})" if rid else " relayhost created"))
    if rid:
        print(c(f"  set MAIL_DEFAULT_RELAYHOST_ID={rid} to auto-assign it to new domains", "90"))
    return 0


# ── parser ────────────────────────────────────────────────────────────────

PROJECT_FILTER_HELP = "only those of this project, by its address; - for those of no project"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tetra", description="Tetra Host CLI — dashboard parity for the terminal.")
    p.add_argument("--version", action="version", version=f"tetra-cli {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("login", help="sign this computer in for 90 days, with a key of its own")
    sp.add_argument("--url")
    sp.add_argument("--email")
    sp.add_argument("--password")
    sp.add_argument("--code", help="two-factor authentication code (if 2FA is enabled)")
    sp.set_defaults(func=cmd_login)

    sub.add_parser(
        "logout", help="sign this computer out and end its key"
    ).set_defaults(func=cmd_logout)

    sub.add_parser("whoami", help="show the current admin").set_defaults(func=cmd_whoami)

    cf = sub.add_parser("cloudflare", help="resell Cloudflare plans + services on a zone").add_subparsers(
        dest="cf_cmd", required=True
    )
    cf.add_parser("services", help="list the resellable Cloudflare catalog").set_defaults(func=cmd_cf_services)
    cf.add_parser("zones", help="your zones with their plan and services").set_defaults(func=cmd_cf_zones)
    sp = cf.add_parser("plans", help="list available plans for a zone")
    sp.add_argument("zone_id")
    sp.set_defaults(func=cmd_cf_plans)
    sp = cf.add_parser("activate-plan", help="activate/upgrade a zone's paid plan")
    sp.add_argument("zone_id")
    sp.add_argument("rate_plan", help="pro | pro_plus | business | enterprise")
    sp.add_argument("--frequency", default="monthly", help="weekly|monthly|quarterly|yearly")
    sp.set_defaults(func=cmd_cf_activate_plan)
    sp = cf.add_parser("activate", help="activate a service on a zone (see `cloudflare services`)")
    sp.add_argument("zone_id")
    sp.add_argument("service", help="service key, e.g. argo, waf_managed")
    sp.set_defaults(func=cmd_cf_activate_service)

    billing = sub.add_parser("billing", help="reseller pricing + charge ledger").add_subparsers(
        dest="billing_cmd", required=True
    )
    billing.add_parser("pricing", help="list pricing rules (platform-admin)").set_defaults(func=cmd_billing_pricing)
    sp = billing.add_parser("set-price", help="set an offering's pricing rule (platform-admin)")
    sp.add_argument("offering", help="offering key, e.g. cf.plan_pro / ai.usage / hetzner.cx32")
    sp.add_argument("--provider", help="cloudflare|openrouter|hetzner")
    sp.add_argument("--shape", default="recurring", choices=["recurring", "metered"])
    sp.add_argument("--wholesale-cents", dest="wholesale_cents", type=int, default=0, help="what Tetra pays")
    sp.add_argument("--unit", help="metered unit label, e.g. '1M tokens'")
    sp.add_argument("--rule", default="markup_percent", choices=["markup_percent", "fixed_margin", "fixed_price"])
    sp.add_argument("--value", type=float, default=30.0, help="percent (markup) or cents (fixed_*)")
    sp.set_defaults(func=cmd_billing_set_price)
    sp = billing.add_parser("quote", help="preview the resale price for an offering")
    sp.add_argument("offering")
    sp.add_argument("--wholesale-cents", dest="wholesale_cents", type=int, help="override / required if no rule")
    sp.set_defaults(func=cmd_billing_quote)
    billing.add_parser("charges", help="show the reseller charge ledger").set_defaults(func=cmd_billing_charges)

    sp = sub.add_parser("audit", help="platform audit log (platform-admin)")
    sp.add_argument("--limit", type=int, default=50, help="max events (1-200)")
    sp.add_argument("--action", help="filter by action substring, e.g. tenant.approve")
    sp.add_argument("--actor", help="filter by actor email substring")
    sp.add_argument("--csv", action="store_true", help="output CSV (for export/piping)")
    sp.set_defaults(func=cmd_audit)

    account = sub.add_parser("account", help="your profile + password").add_subparsers(
        dest="account_cmd", required=True
    )
    account.add_parser("show", help="show your account").set_defaults(func=cmd_account)
    sp = account.add_parser("update", help="update your name or email (a new email asks for your password)")
    sp.add_argument("--name", help="new full name")
    sp.add_argument("--email", help="new email address")
    sp.set_defaults(func=cmd_account_update)
    sp = account.add_parser("photo", help="set your photo (PNG, JPEG or WebP, at most 29 KB)")
    sp.add_argument("file", nargs="?", help="the picture")
    sp.add_argument("--remove", action="store_true", help="remove the photo you have")
    sp.set_defaults(func=cmd_account_photo)
    account.add_parser("password", help="change your password (prompts, never argv)").set_defaults(
        func=cmd_account_password
    )
    sub.add_parser("dashboard", help="show platform metrics").set_defaults(func=cmd_dashboard)
    sp = sub.add_parser("usage", help="what your apps really use, by project, and what your plan allows")
    sp.add_argument("--period", default="7d", choices=["24h", "7d", "30d"])
    sp.add_argument("--account", metavar="SLUG", help="of another account (platform admins)")
    sp.set_defaults(func=cmd_usage)
    sp = sub.add_parser("analytics", help="requests and visitors of all your apps, or of one with its top pages")
    sp.add_argument("project", nargs="?", default="", help="an app's name; leave out for all of them")
    sp.add_argument("--period", default="7d", choices=["24h", "7d", "30d", "90d"])
    sp.set_defaults(func=cmd_analytics)

    sp = sub.add_parser("errors", help="show an engine app's unresolved errors (GlitchTip)")
    sp.add_argument("project", help="engine app (compose project) name")
    sp.set_defaults(func=cmd_errors)

    dns = sub.add_parser("dns", help="manage DNS").add_subparsers(dest="dns_cmd", required=True)
    dns.add_parser("zones", help="list zones").set_defaults(func=cmd_dns_zones)
    sp = dns.add_parser("records", help="list records in a zone")
    sp.add_argument("zone")
    sp.set_defaults(func=cmd_dns_records)
    sp = dns.add_parser("add", help="create a record")
    sp.add_argument("zone")
    sp.add_argument("type")
    sp.add_argument("name")
    sp.add_argument("content")
    sp.add_argument("--ttl", type=int, default=1)
    sp.add_argument("--proxied", action="store_true")
    sp.add_argument("--priority", type=int, default=None, help="of an MX record (10 when left out) or SRV")
    sp.set_defaults(func=cmd_dns_add)
    sp = dns.add_parser("edit", help="update a record; what you don't give stays as it is")
    sp.add_argument("zone")
    sp.add_argument("record")
    sp.add_argument("type")
    sp.add_argument("name")
    sp.add_argument("content")
    sp.add_argument("--ttl", type=int, default=None)
    sp.add_argument("--proxied", action=argparse.BooleanOptionalAction, default=None)
    sp.add_argument("--priority", type=int, default=None)
    sp.set_defaults(func=cmd_dns_edit)
    sp = dns.add_parser("rm", help="delete a record")
    sp.add_argument("zone")
    sp.add_argument("record")
    sp.set_defaults(func=cmd_dns_rm)
    sp = dns.add_parser("export", help="export a zone as a BIND file")
    sp.add_argument("zone")
    sp.add_argument("-o", "--output", help="write to a file instead of stdout")
    sp.set_defaults(func=cmd_dns_export)
    sp = dns.add_parser("import", help="import a BIND file into a zone")
    sp.add_argument("zone")
    sp.add_argument("file")
    sp.set_defaults(func=cmd_dns_import)

    mail_parser = sub.add_parser("mail", help="manage mail (Mailcow)")
    mail_parser.add_argument("--refresh", action="store_true")
    mail_parser.set_defaults(func=cmd_mail)
    mail = mail_parser.add_subparsers(dest="mail_cmd", required=False)
    domain = mail.add_parser("domain", help="manage mail domains").add_subparsers(
        dest="mail_domain_cmd", required=True
    )
    sp = domain.add_parser("add", help="create a mail domain (DKIM + DNS automation)")
    sp.add_argument("domain")
    sp.add_argument("--description", default="")
    sp.add_argument("--quota-mb", type=int, default=10240)
    sp.add_argument("--project", default="", help="the project it belongs to (its slug)")
    sp.set_defaults(func=cmd_mail_domain_add)
    sp = domain.add_parser("rm", help="delete a mail domain")
    sp.add_argument("domain")
    sp.add_argument("--yes", action="store_true")
    sp.set_defaults(func=cmd_mail_domain_rm)
    mailbox = mail.add_parser("mailbox", help="manage mailboxes").add_subparsers(
        dest="mail_mailbox_cmd", required=True
    )
    sp = mailbox.add_parser("add", help="create a mailbox (password prompted, never echoed)")
    sp.add_argument("local_part")
    sp.add_argument("domain")
    sp.add_argument("--name", default="")
    sp.add_argument("--quota-mb", type=int, default=3072)
    sp.add_argument("--make-password", action="store_true", dest="make_password",
                    help="let the panel make the password; it is printed once")
    sp.set_defaults(func=cmd_mail_mailbox_add)
    sp = mailbox.add_parser("edit", help="edit a mailbox (quota, name, active, reset password)")
    sp.add_argument("username")
    sp.add_argument("--quota-mb", type=int, default=None, dest="quota_mb")
    sp.add_argument("--name", default=None)
    sp.add_argument("--activate", action="store_true")
    sp.add_argument("--deactivate", action="store_true")
    sp.add_argument("--reset-password", action="store_true", dest="reset_password",
                    help="prompt for a new password (never echoed)")
    sp.add_argument("--new-password", action="store_true", dest="new_password",
                    help="let the panel make a new password; it is printed once")
    sp.set_defaults(func=cmd_mail_mailbox_edit)
    sp = mailbox.add_parser("rm", help="delete a mailbox")
    sp.add_argument("username")
    sp.add_argument("--yes", action="store_true")
    sp.set_defaults(func=cmd_mail_mailbox_rm)
    apppw = mailbox.add_parser(
        "app-password", help="manage per-mailbox app passwords (IMAP/SMTP)"
    ).add_subparsers(dest="mail_apppw_cmd", required=True)
    sp = apppw.add_parser("list", help="list a mailbox's app passwords")
    sp.add_argument("username")
    sp.set_defaults(func=cmd_mail_apppw_list)
    sp = apppw.add_parser("add", help="create an app password (secret shown once)")
    sp.add_argument("username")
    sp.add_argument("--name", default="Tetra app password")
    sp.set_defaults(func=cmd_mail_apppw_add)
    sp = apppw.add_parser("rm", help="delete an app password by id")
    sp.add_argument("username")
    sp.add_argument("app_passwd_id", type=int)
    sp.add_argument("--yes", action="store_true")
    sp.set_defaults(func=cmd_mail_apppw_rm)
    sp = mail.add_parser("show", help="one domain's mailboxes, aliases, DNS records and webmail")
    sp.add_argument("domain")
    sp.set_defaults(func=cmd_mail_show)
    sp = mail.add_parser("backups", help="a mailbox's backups, and what was brought back")
    sp.add_argument("address", nargs="?")
    sp.add_argument("--deleted", metavar="DOMAIN", help="this domain's deleted mailboxes that can come back")
    sp.set_defaults(func=cmd_mail_backups)
    sp = mail.add_parser("restore", help="bring a mailbox's mail back, into a new folder")
    sp.add_argument("address")
    sp.add_argument("--from", dest="backup", required=True, metavar="ID",
                    help="backup id (a prefix is enough)")
    sp.add_argument("--yes", action="store_true")
    sp.set_defaults(func=cmd_mail_restore)
    sp = mail.add_parser("records", help="check a domain's mail DNS records")
    sp.add_argument("domain")
    sp.add_argument("--fix", action="store_true", help="add the missing ones where DNS is kept here")
    sp.set_defaults(func=cmd_mail_records)
    mail.add_parser("usage", help="mailboxes and mail storage your plan allows").set_defaults(
        func=cmd_mail_usage
    )
    quarantine = mail.add_parser("quarantine", help="held spam / rejected mail")
    quarantine.add_argument("--domain", default=None, help="only mail held for this domain")
    quarantine.set_defaults(func=cmd_mail_quarantine)
    qsub = quarantine.add_subparsers(dest="mail_quarantine_cmd", required=False)
    sp = qsub.add_parser("release", help="release held item(s) to the inbox")
    sp.add_argument("ids", type=int, nargs="+")
    sp.set_defaults(func=cmd_mail_quarantine_release)
    sp = qsub.add_parser("rm", help="delete held item(s)")
    sp.add_argument("ids", type=int, nargs="+")
    sp.add_argument("--yes", action="store_true")
    sp.set_defaults(func=cmd_mail_quarantine_rm)
    sp = mail.add_parser("aliases", help="list aliases")
    sp.add_argument("--refresh", action="store_true")
    sp.set_defaults(func=cmd_mail_aliases)
    alias = mail.add_parser("alias", help="manage aliases").add_subparsers(
        dest="mail_alias_cmd", required=True
    )
    sp = alias.add_parser("add", help="create an alias")
    sp.add_argument("address")
    sp.add_argument("goto")
    sp.set_defaults(func=cmd_mail_alias_add)
    sp = alias.add_parser("rm", help="delete an alias by id")
    sp.add_argument("alias_id", type=int)
    sp.add_argument("--yes", action="store_true")
    sp.set_defaults(func=cmd_mail_alias_rm)
    sp = mail.add_parser("dkim", help="show a domain's DKIM DNS record")
    sp.add_argument("domain")
    sp.set_defaults(func=cmd_mail_dkim)
    relayhost = mail.add_parser("relayhost", help="ESP relay (platform admin)").add_subparsers(
        dest="mail_relayhost_cmd", required=True
    )
    relayhost.add_parser("list", help="list sender-dependent transports").set_defaults(
        func=cmd_mail_relayhost_list
    )
    sp = relayhost.add_parser("add", help="create a sender-dependent transport (password prompted)")
    sp.add_argument("hostname", help="smtp host:port, e.g. smtp.postmarkapp.com:587")
    sp.add_argument("username")
    sp.set_defaults(func=cmd_mail_relayhost_add)

    cf = sub.add_parser("cf", help="Cloudflare zone tools").add_subparsers(dest="cf_cmd", required=True)
    sp = cf.add_parser("settings", help="show zone settings")
    sp.add_argument("zone")
    sp.set_defaults(func=cmd_cf_settings)
    sp = cf.add_parser("set", help="update a zone setting (e.g. ssl full)")
    sp.add_argument("zone")
    sp.add_argument("setting")
    sp.add_argument("value")
    sp.set_defaults(func=cmd_cf_set)
    sp = cf.add_parser("dnssec", help="set DNSSEC status (active|disabled)")
    sp.add_argument("zone")
    sp.add_argument("status")
    sp.set_defaults(func=cmd_cf_dnssec)
    sp = cf.add_parser("purge", help="purge the zone cache")
    sp.add_argument("zone")
    sp.set_defaults(func=cmd_cf_purge)
    sp = cf.add_parser("analytics", help="show zone HTTP analytics")
    sp.add_argument("zone")
    sp.add_argument("--days", type=int, default=7)
    sp.set_defaults(func=cmd_cf_analytics)

    # Naming (ADR 0019): everything in an environment is a service, of type git repository
    # (app), database or template. `tetra templates` is the template catalog; `apps catalog`
    # and `apps install` stay as aliases for existing scripts.
    templates = sub.add_parser(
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
    _add_placement_args(sp)
    sp.set_defaults(func=cmd_apps_install)

    apps = sub.add_parser("apps", help="control running app services (start, stop, logs, …)").add_subparsers(
        dest="apps_cmd", required=True
    )
    sp = apps.add_parser("catalog", help="browse the template catalog (same as `tetra templates list`)")
    sp.add_argument("--search")
    sp.add_argument("--category")
    sp.set_defaults(func=cmd_apps_catalog)
    apps.add_parser("list", help="list installed apps").set_defaults(func=cmd_apps_list)
    sp = apps.add_parser("install", help="add a template as a service (same as `tetra templates install`)")
    sp.add_argument("slug")
    sp.add_argument("--name")
    sp.add_argument("--domain")
    _add_placement_args(sp)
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

    backup = sub.add_parser(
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

    db = sub.add_parser("db", help="managed databases and backups").add_subparsers(
        dest="db_cmd", required=True
    )
    db.add_parser("list", help="list databases").set_defaults(func=cmd_db_list)
    db.add_parser("engines", help="engines and versions on offer").set_defaults(func=cmd_db_engines)
    sp = db.add_parser("create", help="create a database (postgres, mysql, mariadb, redis)")
    sp.add_argument("name")
    sp.add_argument("--engine", default="postgres")
    sp.add_argument("--version")
    _add_placement_args(sp)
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

    deploys = sub.add_parser("deploys", help="build & deploy git repos").add_subparsers(
        dest="deploys_cmd", required=True
    )
    sp = deploys.add_parser("list", help="list recent deployments")
    sp.add_argument("--app", help="only this app's")
    sp.add_argument("--limit", type=int, default=20)
    sp.set_defaults(func=cmd_deploys_list)
    sp = deploys.add_parser("redeploy", help="deploy an app from Git again")
    sp.add_argument("project")
    sp.add_argument("--commit", default="", help="an earlier commit (default: the newest of its branch)")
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
    _add_placement_args(sp)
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
    sp = env.add_parser("list", help="list env vars (secrets masked)")
    sp.add_argument("project")
    sp.set_defaults(func=cmd_deploys_env_list)
    sp = env.add_parser(
        "set", help="set an env var (redeploy to apply); a value may hold ${{service.field}}"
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

    infra = sub.add_parser("infra", help="own infrastructure (Hetzner, platform-admin)").add_subparsers(
        dest="infra_cmd", required=True
    )
    sp = infra.add_parser("list", help="list Hetzner servers")
    sp.set_defaults(func=cmd_infra_list)
    sp = infra.add_parser("provision", help="provision a server (billable); --role mail stands up a dedicated Mailcow host")
    sp.add_argument("name")
    sp.add_argument("--type", help="server type (default from platform config; cx32/8GB for --role mail)")
    sp.add_argument("--image")
    sp.add_argument("--location")
    sp.add_argument("--role", choices=["docker", "mail"], default="docker",
                    help="'docker' bare bootstrap (default) or 'mail' for a dedicated Mailcow host")
    sp.add_argument("--mail-hostname", dest="mail_hostname",
                    help="MX-target FQDN (required for --role mail), e.g. mail.cloud-industry.com")
    sp.set_defaults(func=cmd_infra_provision)
    sp = infra.add_parser("rm", help="delete a server (stops billing)")
    sp.add_argument("server_id", type=int)
    sp.set_defaults(func=cmd_infra_rm)

    domains = sub.add_parser("domains", help="custom domains for native apps").add_subparsers(
        dest="domains_cmd", required=True
    )
    sp = domains.add_parser("list", help="list custom domains")
    sp.add_argument("--project")
    sp.set_defaults(func=cmd_domains_list)
    sp = domains.add_parser("overview", help="every domain with its DNS, mail and hostnames")
    sp.add_argument("--json", action="store_true", help="print the raw JSON")
    sp.set_defaults(func=cmd_domains_overview)
    sp = domains.add_parser("add", help="claim a domain for an app (prints DNS instructions)")
    sp.add_argument("project")
    sp.add_argument("hostname")
    sp.set_defaults(func=cmd_domains_add)
    sp = domains.add_parser("check", help="look again whether a domain opens its app")
    sp.add_argument("hostname")
    sp.set_defaults(func=cmd_domains_check)
    sp = domains.add_parser("verify", help="verify the DNS TXT challenge")
    sp.add_argument("domain_id", help="the domain, or its id")
    sp.set_defaults(func=cmd_domains_verify)
    sp = domains.add_parser("rm", help="remove a domain")
    sp.add_argument("domain_id", help="the domain, or its id")
    sp.set_defaults(func=cmd_domains_rm)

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

    mcp = sub.add_parser(
        "mcp", help="AI apps that look at projects and act for you (MCP)"
    ).add_subparsers(dest="mcp_cmd", required=True)
    sp = mcp.add_parser("serve", help="serve MCP over stdio (reads open; writes gated)")
    sp.add_argument("--allow-writes", dest="allow_writes", action="store_true",
                    help="expose write tools (each call still requires confirm=true)")
    sp.set_defaults(func=cmd_mcp_serve)
    mcp.add_parser("keys", help="your connected AI apps").set_defaults(func=cmd_mcp_keys)
    sp = mcp.add_parser("connect", help="make a key for one AI app (shown once)")
    sp.add_argument("name", help='what to call it, such as "Claude on my laptop"')
    sp.add_argument("--allow-changes", dest="allow_changes", action="store_true",
                    help="it may change things too (each call still requires confirm=true)")
    sp.add_argument("--days", type=int, default=90, choices=[30, 90, 365])
    sp.set_defaults(func=cmd_mcp_connect)
    sp = mcp.add_parser("disconnect", help="disconnect an AI app at once")
    sp.add_argument("name")
    sp.set_defaults(func=cmd_mcp_disconnect)

    tokens = sub.add_parser(
        "tokens", help="personal API tokens (create/list/revoke) for CLI + CI"
    ).add_subparsers(dest="tokens_cmd", required=True)
    tokens.add_parser("list", help="list your API tokens").set_defaults(func=cmd_tokens_list)
    sp = tokens.add_parser("create", help="mint a new token (secret shown once)")
    sp.add_argument("name", help="a label for the token, e.g. 'ci' or 'laptop'")
    sp.add_argument("--read-only", action="store_true", dest="read_only",
                    help="least-privilege: the token may only make GET requests")
    sp.add_argument("--expires-in-days", type=int, default=None, dest="expires_in_days",
                    help="optional expiry in days (default: never)")
    sp.set_defaults(func=cmd_tokens_create)
    sp = tokens.add_parser("revoke", help="revoke a token by id")
    sp.add_argument("token_id")
    sp.set_defaults(func=cmd_tokens_revoke)

    twofa = sub.add_parser(
        "2fa", help="two-factor authentication (status/enable/disable)"
    ).add_subparsers(dest="twofa_cmd", required=True)
    twofa.add_parser("status", help="show whether 2FA is enabled").set_defaults(func=cmd_2fa_status)
    sp = twofa.add_parser("enable", help="enroll an authenticator app and turn 2FA on")
    sp.add_argument("--code", help="verification code (otherwise prompted)")
    sp.set_defaults(func=cmd_2fa_enable)
    sp = twofa.add_parser("disable", help="turn 2FA off (re-verifies your password)")
    sp.add_argument("--password", help="account password (otherwise prompted)")
    sp.set_defaults(func=cmd_2fa_disable)

    notif = sub.add_parser(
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

    monitors = sub.add_parser(
        "monitors", help="HTTP uptime monitors (probed each minute; alert on down/up)"
    ).add_subparsers(dest="monitors_cmd", required=True)
    sp = monitors.add_parser("list", help="list uptime monitors")
    sp.add_argument("--project", default="", help=PROJECT_FILTER_HELP)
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

    ai = sub.add_parser("ai", help="AI-assisted ops + resell AI models (OpenRouter)").add_subparsers(
        dest="ai_cmd", required=True
    )
    sp = ai.add_parser("explain", help="explain a deployment's build outcome + suggest fixes")
    sp.add_argument("deployment_id")
    sp.set_defaults(func=cmd_ai_explain)
    sp = ai.add_parser(
        "explain-error", help="explain a captured runtime error (Errors tab) + suggest fixes"
    )
    sp.add_argument("project", help="engine app (compose project) name")
    sp.add_argument("issue_id", help="the GlitchTip issue id (from `tetra` errors / the Errors tab)")
    sp.set_defaults(func=cmd_ai_explain_error)
    sp = ai.add_parser("models", help="list the resellable model catalog")
    sp.add_argument("--limit", type=int, default=30, help="max models to show")
    sp.set_defaults(func=cmd_ai_models)
    sp = ai.add_parser("keys", help="list this tenant's provisioned AI keys")
    sp.add_argument("--project", default="", help=PROJECT_FILTER_HELP)
    sp.set_defaults(func=cmd_ai_keys)
    sp = ai.add_parser("provision", help="mint a per-tenant runtime key (secret shown once)")
    sp.add_argument("label")
    sp.add_argument("--limit", type=float, help="credit spend cap (USD)")
    sp.add_argument("--reset", default="monthly", help="daily|weekly|monthly")
    sp.add_argument("--project", default="", help="the project it belongs to, by its address")
    sp.set_defaults(func=cmd_ai_provision)
    sp = ai.add_parser("move", help="put a key of no project into a project")
    sp.add_argument("hash")
    sp.add_argument("--project", required=True, help="the project, by its address")
    sp.set_defaults(func=cmd_ai_move)
    sp = ai.add_parser("limit", help="update a key's spend cap / enable-disable")
    sp.add_argument("hash")
    sp.add_argument("--limit", type=float, help="new credit spend cap (USD)")
    sp.add_argument("--disable", action="store_true", help="disable the key")
    sp.add_argument("--enable", action="store_true", help="re-enable the key")
    sp.set_defaults(func=cmd_ai_limit)
    sp = ai.add_parser("revoke", help="revoke (delete) a provisioned key")
    sp.add_argument("hash")
    sp.set_defaults(func=cmd_ai_revoke)
    ai.add_parser("status", help="show AI billing mode + shared gateway balance").set_defaults(
        func=cmd_ai_status
    )
    sp = ai.add_parser("chat", help="run a metered gateway chat completion")
    sp.add_argument("model", help="model id (e.g. openai/gpt-4o-mini)")
    sp.add_argument("prompt", help="the user prompt")
    sp.set_defaults(func=cmd_ai_chat)
    sp = ai.add_parser("usage", help="this tenant's AI spend (totals + per-model)")
    sp.add_argument("--days", type=int, default=30)
    sp.set_defaults(func=cmd_ai_usage)

    credits = sub.add_parser(
        "credits", help="prepaid AI credit wallet"
    ).add_subparsers(dest="credits_cmd", required=True)
    credits.add_parser("balance", help="show this tenant's balance + recent transactions").set_defaults(
        func=cmd_credits_balance
    )
    sp = credits.add_parser("topup", help="add credit to a tenant (platform-admin)")
    sp.add_argument("tenant", help="tenant id")
    sp.add_argument("amount", type=float, help="amount in USD")
    sp.set_defaults(func=cmd_credits_topup)

    jobs = sub.add_parser(
        "jobs", help="scheduled jobs — cron-triggered HTTP calls"
    ).add_subparsers(dest="jobs_cmd", required=True)
    sp = jobs.add_parser("list", help="list scheduled jobs")
    sp.add_argument("--project", default="", help=PROJECT_FILTER_HELP)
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

    plugins = sub.add_parser(
        "plugins", help="plugins: see which are on, switch them on or off (platform admins)"
    ).add_subparsers(dest="plugins_cmd", required=True)
    for name, text, func in (
        ("list", "list plugins and whether they are on", cmd_plugins_list),
        ("on", "switch a plugin on", cmd_plugins_switch),
        ("off", "switch a plugin off; its data is kept", cmd_plugins_switch),
    ):
        sp = plugins.add_parser(name, help=text)
        if name != "list":
            sp.add_argument("plugin", help="its key, as `tetra plugins list` shows it")
        if name == "off":
            sp.add_argument("--yes", action="store_true")
        sp.add_argument("--platform", action="store_true", help="for every team (platform-admin)")
        sp.set_defaults(func=func, enabled=name == "on")
    sp = plugins.add_parser("settings", help="see what your team set for a plugin, or change it")
    sp.add_argument("plugin", help="its key, as `tetra plugins list` shows it")
    sp.add_argument("change", nargs="*", metavar="setting=value")
    sp.set_defaults(func=cmd_plugins_settings)

    team = sub.add_parser(
        "team", help="team & access — invite members, manage roles"
    ).add_subparsers(dest="team_cmd", required=True)
    team.add_parser("list", help="list members + pending invites").set_defaults(func=cmd_team_list)
    sp = team.add_parser("invite", help="invite a teammate by email (returns a share link)")
    sp.add_argument("email")
    sp.add_argument("--role", default="member", choices=["member", "admin"])
    sp.set_defaults(func=cmd_team_invite)
    sp = team.add_parser("revoke", help="revoke a pending invite")
    sp.add_argument("invite_id")
    sp.set_defaults(func=cmd_team_revoke)
    sp = team.add_parser("role", help="change a member's role")
    sp.add_argument("member_id")
    sp.add_argument("role", choices=["member", "admin", "owner"])
    sp.set_defaults(func=cmd_team_role)
    sp = team.add_parser("remove", help="deactivate a member")
    sp.add_argument("member_id")
    sp.set_defaults(func=cmd_team_remove)
    sp = team.add_parser("disconnect-ai", help="disconnect every AI app of a member (owners)")
    sp.add_argument("member_id")
    sp.set_defaults(func=cmd_team_disconnect_ai)
    sp = team.add_parser("activity", help="what happened in the team, newest first")
    sp.add_argument("--limit", type=int, default=50)
    sp.add_argument("--before", default="", help="the time of the last event seen, for older ones")
    sp.add_argument("--project", default="", help="only what changed in this project")
    sp.set_defaults(func=cmd_team_activity)
    sp = team.add_parser("rename", help="rename the team (owners and admins)")
    sp.add_argument("name")
    sp.set_defaults(func=cmd_team_rename)

    sso = sub.add_parser(
        "sso", help="single sign-on (OIDC) configuration"
    ).add_subparsers(dest="sso_cmd", required=True)
    sso.add_parser("show", help="show the workspace SSO config").set_defaults(func=cmd_sso_show)
    sp = sso.add_parser("set", help="configure OIDC single sign-on")
    sp.add_argument("--issuer", default="", help="OIDC issuer URL")
    sp.add_argument("--client-id", default="", dest="client_id")
    sp.add_argument("--client-secret", default="", dest="client_secret",
                    help="leave blank to keep the stored secret")
    sp.add_argument("--domains", default="", help="comma-separated allowed email domains")
    sp.add_argument("--role", default="member", choices=["member", "admin"])
    sp.add_argument("--label", default="OpenID Connect", help="provider display name")
    sp.add_argument("--disabled", action="store_true", help="save but keep SSO disabled")
    sp.set_defaults(func=cmd_sso_set)
    sso.add_parser("disable", help="remove the SSO config").set_defaults(func=cmd_sso_disable)

    storage = sub.add_parser(
        "storage", help="object storage — resold R2 buckets"
    ).add_subparsers(dest="storage_cmd", required=True)
    sp = storage.add_parser("list", help="list this tenant's buckets")
    sp.add_argument("--project", default="", help=PROJECT_FILTER_HELP)
    sp.set_defaults(func=cmd_storage_list)
    sp = storage.add_parser("create", help="provision a bucket (S3 creds shown once)")
    sp.add_argument("name")
    sp.add_argument("--project", default="", help="the project it belongs to, by its address")
    sp.set_defaults(func=cmd_storage_create)
    sp = storage.add_parser("move", help="put a bucket of no project into a project")
    sp.add_argument("name")
    sp.add_argument("--project", required=True, help="the project, by its address")
    sp.set_defaults(func=cmd_storage_move)
    sp = storage.add_parser("rm", help="delete an empty bucket")
    sp.add_argument("name")
    sp.set_defaults(func=cmd_storage_rm)

    previews = sub.add_parser(
        "previews", help="per-branch preview environments"
    ).add_subparsers(dest="previews_cmd", required=True)
    sp = previews.add_parser("list", help="list preview environments")
    sp.add_argument("--project", default=None)
    sp.set_defaults(func=cmd_previews_list)
    sp = previews.add_parser("rm", help="tear down a preview environment")
    sp.add_argument("preview_id")
    sp.set_defaults(func=cmd_previews_rm)

    plans = sub.add_parser("plans", help="manage subscription plans (platform-admin)").add_subparsers(
        dest="plans_cmd", required=True
    )
    sp = plans.add_parser("list", help="list plans")
    sp.add_argument("--include-archived", dest="include_archived", action="store_true",
                    help="include archived plans")
    sp.set_defaults(func=cmd_plans_list)
    sp = plans.add_parser("create", help="create a plan")
    sp.add_argument("key", help="unique machine key (e.g. starter)")
    sp.add_argument("name", help="display name")
    sp.add_argument("--price-cents", dest="price_cents", type=int, required=True)
    sp.add_argument("--currency", default="USD")
    sp.add_argument("--max-apps", dest="max_apps", type=int, required=True)
    sp.add_argument("--max-domains", dest="max_domains", type=int, required=True)
    sp.add_argument("--description")
    sp.add_argument("--cpu-millicores", dest="cpu_millicores", type=int, required=True)
    sp.add_argument("--mem-mb", dest="mem_mb", type=int, required=True)
    sp.add_argument("--disk-mb", dest="disk_mb", type=int, required=True)
    sp.add_argument("--sort-order", dest="sort_order", type=int, default=None)
    sp.add_argument("--max-mailboxes", dest="max_mailboxes", type=int, default=None)
    sp.add_argument("--mail-storage-mb", dest="mail_storage_mb", type=int, default=None)
    sp.set_defaults(func=cmd_plans_create)
    sp = plans.add_parser("edit", help="update a plan (only flags provided are sent)")
    sp.add_argument("plan_id", help="plan ID")
    sp.add_argument("--name")
    sp.add_argument("--description")
    sp.add_argument("--price-cents", dest="price_cents", type=int, default=None)
    sp.add_argument("--currency")
    sp.add_argument("--max-apps", dest="max_apps", type=int, default=None)
    sp.add_argument("--max-domains", dest="max_domains", type=int, default=None)
    sp.add_argument("--cpu-millicores", dest="cpu_millicores", type=int, default=None)
    sp.add_argument("--mem-mb", dest="mem_mb", type=int, default=None)
    sp.add_argument("--disk-mb", dest="disk_mb", type=int, default=None)
    sp.add_argument("--sort-order", dest="sort_order", type=int, default=None)
    sp.add_argument("--max-mailboxes", dest="max_mailboxes", type=int, default=None)
    sp.add_argument("--mail-storage-mb", dest="mail_storage_mb", type=int, default=None)
    sp.set_defaults(func=cmd_plans_edit)
    sp = plans.add_parser("archive", help="archive a plan")
    sp.add_argument("plan_id", help="plan ID")
    sp.set_defaults(func=cmd_plans_archive)

    accounts = sub.add_parser(
        "accounts", help="every account on the platform, and new ones (platform admins)"
    ).add_subparsers(dest="accounts_cmd", required=True)
    accounts.add_parser("list", help="accounts with their owners").set_defaults(func=cmd_accounts_list)
    sp = accounts.add_parser("show", help="one account: its people, projects and use of its plan")
    sp.add_argument("slug", help="the account, as `tetra accounts list` shows it")
    sp.set_defaults(func=cmd_accounts_show)
    sp = accounts.add_parser("new", help="make an account, and a link for its owner")
    sp.add_argument("name")
    sp.add_argument("--owner", required=True, metavar="EMAIL", help="the owner's email")
    sp.add_argument("--plan", default="", help="the plan's key, from `tetra plans list`")
    sp.set_defaults(func=cmd_accounts_new)
    sp = accounts.add_parser("owner-link", help="a new link for an owner; the one before stops working")
    sp.add_argument("slug")
    sp.add_argument("email")
    sp.set_defaults(func=cmd_accounts_owner_link)
    sp = accounts.add_parser("cancel-link", help="end a link that wasn't used, such as one to a wrong address")
    sp.add_argument("slug")
    sp.add_argument("email")
    sp.set_defaults(func=cmd_accounts_cancel_link)

    panel_mail = sub.add_parser(
        "panel-mail", help="the panel's own email: its setup and what it sent (platform admins)"
    ).add_subparsers(dest="panel_mail_cmd", required=True)
    panel_mail.add_parser("show", help="how it is set up; never the password").set_defaults(
        func=cmd_panel_mail_show
    )
    sp = panel_mail.add_parser("set", help="change the setup; what isn't named stays as it is")
    sp.add_argument("--host", help="the SMTP server")
    sp.add_argument("--port", type=int)
    sp.add_argument("--security", choices=["starttls", "tls", "none"])
    sp.add_argument("--user", dest="username", help="the user name at the server")
    sp.add_argument("--password", action="store_true", help="ask for a new password here; it is never an argument")
    sp.add_argument("--from", dest="from_address", metavar="EMAIL", help="the address messages come from")
    sp.add_argument("--name", dest="from_name", help="the name beside that address")
    sp.add_argument("--reply-to", dest="reply_to", metavar="EMAIL")
    switch = sp.add_mutually_exclusive_group()
    switch.add_argument("--on", dest="enabled", action="store_true", default=None, help="send email")
    switch.add_argument("--off", dest="enabled", action="store_false", default=None, help="send nothing")
    sp.set_defaults(func=cmd_panel_mail_set)
    panel_mail.add_parser("test", help="send a test message to your own address").set_defaults(
        func=cmd_panel_mail_test
    )
    panel_mail.add_parser("log", help="the last 50 messages, without their text").set_defaults(
        func=cmd_panel_mail_log
    )

    tenants = sub.add_parser("tenants", help="manage tenants (platform-admin)").add_subparsers(
        dest="tenants_cmd", required=True
    )
    tenants.add_parser("list", help="list all tenants").set_defaults(func=cmd_tenants_list)
    for _action, _help in (
        ("approve", "approve a pending tenant"),
        ("reject", "reject a pending tenant"),
        ("suspend", "suspend an active tenant"),
        ("reactivate", "reactivate a suspended tenant"),
    ):
        _sp = tenants.add_parser(_action, help=_help)
        _sp.add_argument("slug", help="tenant slug")
        _sp.set_defaults(func=globals()[f"cmd_tenants_{_action}"])

    _sp = tenants.add_parser("plan", help="put a team on another plan")
    _sp.add_argument("slug", help="team slug")
    _sp.add_argument("plan", help="the plan's key, from `tetra plans list`")
    _sp.add_argument(
        "--even-if-over", action="store_true",
        help="also when the team has more than the plan allows: it keeps that, but can't add more",
    )
    _sp.set_defaults(func=cmd_tenants_plan)

    admin = sub.add_parser("admin", help="platform operator tools (platform-admin)").add_subparsers(
        dest="admin_cmd", required=True
    )
    admin.add_parser(
        "overview", help="platform command center: counts, pending approvals, recent activity"
    ).set_defaults(func=cmd_admin_overview)

    sp = sub.add_parser("teams", help="list the teams you can see, or show one")
    sp.add_argument("team", nargs="?", help="team slug or id")
    sp.set_defaults(func=cmd_teams)

    projects = sub.add_parser(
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

    envs = sub.add_parser(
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

    sp = sub.add_parser(
        "services", help="every service (app, database, template) with its project and environment"
    )
    sp.add_argument("--team")
    sp.add_argument("--project")
    sp.add_argument("--environment")
    sp.add_argument("--all", action="store_true", help="every team's services (platform-admin)")
    sp.set_defaults(func=cmd_workspace_apps)

    workspace = sub.add_parser(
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

    imports = sub.add_parser(
        "import", help="move existing Coolify apps onto the Tetra Engine (platform-admin)"
    ).add_subparsers(dest="import_cmd", required=True)
    imports.add_parser("list", help="list import runs").set_defaults(func=cmd_import_list)
    sp = imports.add_parser("show", help="show an import run")
    sp.add_argument("run_id")
    sp.add_argument("--log", action="store_true", help="print the step log")
    sp.set_defaults(func=cmd_import_show)
    sp = imports.add_parser("coolify", help="plan importing a Coolify app (read-only)")
    sp.add_argument("app_uuid", help="Coolify application uuid")
    sp.add_argument("--project", required=True, help="engine project name for the imported stack")
    sp.add_argument(
        "--stage-exclude",
        help="comma-separated services to leave out of the trial copy (default: background workers)",
    )
    sp.set_defaults(func=cmd_import_coolify)
    for _action, _help in (
        ("stage", "start a trial copy on shifted ports; the Coolify app keeps serving"),
        ("cutover", "stop the Coolify app and serve from the engine on the same ports"),
        ("rollback", "stop the engine stack and restart the Coolify app"),
        ("finalize", "end a live import: remove the stopped Coolify containers (volumes kept)"),
    ):
        _sp = imports.add_parser(_action, help=_help)
        _sp.add_argument("run_id")
        _sp.add_argument("--follow", action="store_true", help="stream the step log until done")
        if _action != "stage":
            _sp.add_argument("--yes", action="store_true")
        _sp.set_defaults(func=globals()[f"cmd_import_{_action}"])

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result: Any = args.func(args)
        return int(result or 0)
    except TetraError as exc:
        if exc.status == 401 and str(exc) in _RAN_OUT:
            return die("Your sign-in has run out or was ended. Run `tetra login`.")
        suffix = f" (HTTP {exc.status})" if exc.status else ""
        return die(f"{exc}{suffix}")
    except httpx.TimeoutException:
        return die(
            "the panel didn't answer in time. The work may still be going on, so look at the "
            "result before you try again."
        )
    except httpx.TransportError:
        return die("the panel can't be reached. Check the address and your connection.")
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
