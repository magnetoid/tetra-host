"""What teams can add: AI models, file storage and Cloudflare."""

import argparse
import getpass
from typing import Any

from tetra_cli import panel
from tetra_cli.output import c, die, print_table, status_color


def cmd_cf_services(args: argparse.Namespace) -> int:
    rows = panel.client().cf_services()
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
    answer = panel.client().cf_zones()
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
    rows = panel.client().cf_zone_plans(args.zone_id)
    if not isinstance(rows, list) or not rows:
        print(c("no plans (or zone not accessible)", "90"))
        return 0
    for p in rows:
        mark = c("✓", "32") if p.get("is_subscribed") else " "
        print(f"{mark} {c(p.get('id', ''), '1;36')}  {p.get('name', '')}  "
              f"{p.get('price', 0)} {p.get('currency', '')}/{p.get('frequency', '')}")
    return 0


def cmd_cf_activate_plan(args: argparse.Namespace) -> int:
    r = panel.client().cf_activate_plan(args.zone_id, args.rate_plan, args.frequency)
    print(c("✓", "32") + f" plan {args.rate_plan} → {r.get('state', 'requested')} "
          f"({r.get('price', 0)} {r.get('currency', '')}/{r.get('frequency', '')})")
    return 0


def cmd_cf_activate_service(args: argparse.Namespace) -> int:
    r = panel.client().cf_activate_service(args.zone_id, args.service)
    print(c("✓", "32") + f" {r.get('service', args.service)}: {r.get('note', 'activated')}")
    return 0


def _price(model: dict) -> str:
    if model.get("gone"):
        return "not available any more"
    if not model.get("fixed_price"):
        return "no fixed price"
    more = "from " if model.get("rises") else ""
    return f"{more}${model['price_in']:g} in, ${model['price_out']:g} out"


def cmd_ai_models(args: argparse.Namespace) -> int:
    r = panel.client().llm_models()
    words = args.words.lower().split()
    rows = [
        m for m in r.get("models", [])
        if (m["on"] or not args.on) and all(w in f"{m['id']} {m['name']} {m['maker']}".lower() for w in words)
    ]
    if r.get("manages") and not r.get("source"):
        print(c("There is no key for AI models yet. Set it with: tetra ai source set", "33"))
        return 0
    if not rows:
        print(c("no models", "90"))
        return 0
    for m in rows[: args.limit]:
        mark = c("on ", "32") if m["on"] else c("off", "90")
        print(f"{mark}  {c(m['id'], '1;36')}  {m['name']}  {c(_price(m), '90')}")
    print(c(f"\n{min(len(rows), args.limit)} of {len(rows)} models. Prices are for a million tokens.", "90"))
    return 0


def cmd_ai_switch(args: argparse.Namespace) -> int:
    r = panel.client().llm_switch(args.model, on=args.to)
    print(c("✓", "32") + f" {r['id']} is {'on' if r['on'] else 'off'}")
    return 0


def cmd_ai_accounts(args: argparse.Namespace) -> int:
    client = panel.client()
    if args.to:
        r = client.llm_account(args.account, on=args.to == "on")
        print(c("✓", "32") + f" {r['name']} {'may use AI models' if r['on'] else 'can no longer use AI models'}")
        return 0
    for a in client.llm_accounts():
        print(f"{c('on ', '32') if a['on'] else c('off', '90')}  {c(a['account'], '1;36')}  {a['name']}")
    return 0


def cmd_ai_source_set(_: argparse.Namespace) -> int:
    """Asked for on the terminal, so that the key stays out of the shell's history."""
    r = panel.client().llm_source(getpass.getpass("API key for AI models: "))
    print(c("✓", "32") + f" the key that ends in {r['ends_in']} works")
    return 0


def cmd_ai_source_remove(_: argparse.Namespace) -> int:
    panel.client().llm_source_remove()
    print(c("✓", "32") + " the key is removed. Which models are on is kept")
    return 0


def cmd_ai_keys(args: argparse.Namespace) -> int:
    rows = panel.client().ai_keys()
    rows = panel.in_project(rows, args.project) if isinstance(rows, list) else rows
    if not isinstance(rows, list) or not rows:
        print(c("no AI keys provisioned", "90"))
        return 0
    for k in rows:
        state = c("disabled", "31") if k.get("disabled") else c("active", "32")
        limit = k.get("limit")
        print(f"{c(k.get('hash', ''), '1;36')}  {k.get('label') or k.get('name', '')}  "
              f"usage {k.get('usage', 0)}/{limit if limit is not None else '∞'}  [{state}]"
              f"{panel.project_note(k)}")
    return 0


def cmd_ai_move(args: argparse.Namespace) -> int:
    r = panel.client().ai_move(args.hash, args.project)
    name = r.get("label", args.hash) if isinstance(r, dict) else args.hash
    print(c("✓", "32") + f" key '{name}' is now in {args.project}")
    return 0


def cmd_ai_provision(args: argparse.Namespace) -> int:
    r = panel.client().ai_provision(
        args.label, limit=args.limit, limit_reset=args.reset, project=args.project
    )
    print(c("✓ AI key provisioned", "1;32") + f"  {r.get('label', '')} (hash {r.get('hash', '')})")
    if r.get("key"):
        print(c(f"  key: {r['key']}  (shown once — hand it to the tenant now)", "33"))
    if r.get("address"):
        print(f"  address: {r['address']}  (in the form of OpenAI's API)")
    return 0


def cmd_ai_limit(args: argparse.Namespace) -> int:
    disabled = True if args.disable else (False if args.enable else None)
    r = panel.client().ai_update(args.hash, limit=args.limit, disabled=disabled)
    print(c("✓", "32") + f" key {args.hash} updated (limit={r.get('limit', '?')})")
    return 0


def cmd_ai_revoke(args: argparse.Namespace) -> int:
    panel.client().ai_revoke(args.hash)
    print(c("✓", "32") + f" key {args.hash} revoked")
    return 0


def cmd_ai_status(args: argparse.Namespace) -> int:
    s = panel.client().ai_status()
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
    r = panel.client().ai_chat(args.model, args.prompt)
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
    r = panel.client().ai_usage(args.days)
    if not isinstance(r, dict):
        return die("could not fetch usage")
    print(c(f"AI usage — last {args.days}d", "1;36")
          + f"  {r.get('total_requests', 0)} calls  billed {c('$' + format(r.get('total_billed_usd', 0), '.4f'), '32')}"
          + f"  cost ${r.get('total_cost_usd', 0):.4f}")
    for m in r.get("by_model", []):
        print(f"  {c(m.get('model', ''), '36')}  {m.get('requests', 0)} calls  ${m.get('billed_usd', 0):.4f}")
    return 0


def cmd_credits_balance(args: argparse.Namespace) -> int:
    r = panel.client().credits_balance()
    if not isinstance(r, dict):
        return die("could not fetch balance")
    print(c(f"AI credit balance: ${r.get('balance_usd', 0):.4f}", "1;32"))
    for t in r.get("transactions", [])[:10]:
        sign = "+" if t.get("amount_usd", 0) >= 0 else ""
        print(f"  {c(t.get('kind', ''), '90')}  {sign}${t.get('amount_usd', 0):.4f}  {c(t.get('reference', ''), '90')}")
    return 0


def cmd_credits_topup(args: argparse.Namespace) -> int:
    r = panel.client().credits_topup(args.tenant, args.amount)
    if not isinstance(r, dict):
        return die("top-up failed (platform-admin only)")
    print(c("✓", "32") + f" topped up {args.tenant} — new balance ${r.get('balance_usd', 0):.4f}")
    return 0


def cmd_storage_list(args: argparse.Namespace) -> int:
    rows = panel.client().storage_buckets()
    rows = panel.in_project(rows, args.project) if isinstance(rows, list) else rows
    if not isinstance(rows, list) or not rows:
        print(c("no buckets", "90"))
        return 0
    for b in rows:
        print(f"{c(b.get('name', ''), '1;36')}  {c(b.get('endpoint', ''), '90')}{panel.project_note(b)}")
    return 0


def cmd_storage_move(args: argparse.Namespace) -> int:
    r = panel.client().storage_move(args.name, args.project)
    name = r.get("label", args.name) if isinstance(r, dict) else args.name
    print(c("✓", "32") + f" bucket '{name}' is now in {args.project}")
    return 0


def cmd_storage_create(args: argparse.Namespace) -> int:
    r = panel.client().storage_create(args.name, project=args.project)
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
    panel.client().storage_delete(args.name)
    print(c("✓", "32") + f" bucket {args.name} deleted")
    return 0


def cmd_cf_settings(args: argparse.Namespace) -> int:
    data = panel.client().zone_settings(args.zone)
    print_table(["SETTING", "VALUE"], [[key, status_color(str(value))] for key, value in data.items()])
    return 0


def cmd_cf_set(args: argparse.Namespace) -> int:
    panel.client().zone_set(args.zone, args.setting, args.value)
    print(c("✓", "32") + f" {args.setting} = {args.value}")
    return 0


def cmd_cf_dnssec(args: argparse.Namespace) -> int:
    panel.client().zone_dnssec(args.zone, args.status)
    print(c("✓", "32") + f" DNSSEC {args.status}")
    return 0


def cmd_cf_purge(args: argparse.Namespace) -> int:
    panel.client().zone_purge(args.zone, everything=True)
    print(c("✓", "32") + " cache purge requested")
    return 0


def cmd_cf_analytics(args: argparse.Namespace) -> int:
    data = panel.client().zone_analytics(args.zone, days=args.days)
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
    d = panel.client().explain_deployment(args.deployment_id)
    if not isinstance(d, dict):
        return die("could not fetch diagnosis")
    _print_diagnosis(d)
    return 0


def cmd_ai_explain_error(args: argparse.Namespace) -> int:
    d = panel.client().explain_error(args.project, args.issue_id)
    if not isinstance(d, dict):
        return die("could not fetch diagnosis")
    if d.get("title"):
        culprit = f"  ({d['culprit']})" if d.get("culprit") else ""
        print(c(f"⚠ {d['title']}", "1;33") + culprit)
    _print_diagnosis(d)
    return 0


def add_to(commands: Any) -> None:
    ai = commands.add_parser("ai", help="AI-assisted ops + resell AI models (OpenRouter)").add_subparsers(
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
    sp = ai.add_parser("models", help="the AI models that are on (platform admins: all there are)")
    sp.add_argument("words", nargs="?", default="", help="words from the name, the maker or the id")
    sp.add_argument("--on", action="store_true", help="only those that are switched on")
    sp.add_argument("--limit", type=int, default=30, help="max models to show")
    sp.set_defaults(func=cmd_ai_models)
    for word, to in (("on", True), ("off", False)):
        sp = ai.add_parser(word, help=f"switch a model {word} (platform admins)")
        sp.add_argument("model", help="its id, as in: tetra ai models")
        sp.set_defaults(func=cmd_ai_switch, to=to)
    accounts = ai.add_parser("accounts", help="the accounts that may use the models (platform admins)")
    accounts.set_defaults(func=cmd_ai_accounts, to="")
    who = accounts.add_subparsers(dest="accounts_cmd")
    for to in ("on", "off"):
        sp = who.add_parser(to, help="let an account use them" if to == "on" else "stop an account from using them")
        sp.add_argument("account", help="its address")
        sp.set_defaults(func=cmd_ai_accounts, to=to)
    source = ai.add_parser("source", help="the key that models are asked with (platform admins)").add_subparsers(
        dest="source_cmd", required=True
    )
    source.add_parser("set", help="enter the key; it is checked first").set_defaults(func=cmd_ai_source_set)
    source.add_parser("remove", help="remove the key").set_defaults(func=cmd_ai_source_remove)
    sp = ai.add_parser("keys", help="list this tenant's provisioned AI keys")
    sp.add_argument("--project", default="", help=panel.PROJECT_FILTER_HELP)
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

    credits = commands.add_parser(
        "credits", help="prepaid AI credit wallet"
    ).add_subparsers(dest="credits_cmd", required=True)
    credits.add_parser("balance", help="show this tenant's balance + recent transactions").set_defaults(
        func=cmd_credits_balance
    )
    sp = credits.add_parser("topup", help="add credit to a tenant (platform-admin)")
    sp.add_argument("tenant", help="tenant id")
    sp.add_argument("amount", type=float, help="amount in USD")
    sp.set_defaults(func=cmd_credits_topup)

    storage = commands.add_parser(
        "storage", help="object storage — resold R2 buckets"
    ).add_subparsers(dest="storage_cmd", required=True)
    sp = storage.add_parser("list", help="list this tenant's buckets")
    sp.add_argument("--project", default="", help=panel.PROJECT_FILTER_HELP)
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

    cf = commands.add_parser("cloudflare", help="resell Cloudflare plans + services on a zone").add_subparsers(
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

    cf = commands.add_parser("cf", help="Cloudflare zone tools").add_subparsers(dest="cf_cmd", required=True)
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
