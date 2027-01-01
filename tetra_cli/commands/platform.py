"""The panel itself (platform admins, plugins also for teams)."""

import argparse
from typing import Any

from tetra_cli import panel
from tetra_cli.output import c, die, print_table


def cmd_plugins_list(args: argparse.Namespace) -> int:
    rows = []
    for plugin in panel.client().plugins(platform=args.platform):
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
    client = panel.client()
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
    client = panel.client()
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


def _fmt_cents(cents: int) -> str:
    return f"${cents / 100:.2f}"


def cmd_billing_pricing(args: argparse.Namespace) -> int:
    rows = panel.client().billing_pricing()
    if not isinstance(rows, list) or not rows:
        print(c("no pricing rules set", "90"))
        return 0
    for r in rows:
        print(f"{c(r.get('offering_key', ''), '1;36')}  {r.get('rule', '')}={r.get('rule_value', 0)}  "
              f"wholesale {_fmt_cents(r.get('wholesale_cost_cents', 0))} → "
              f"resale {c(_fmt_cents(r.get('resale_price_cents', 0)), '32')}  [{r.get('cost_shape', '')}]")
    return 0


def cmd_billing_set_price(args: argparse.Namespace) -> int:
    r = panel.client().billing_set_price(
        args.offering, provider=args.provider or "", cost_shape=args.shape,
        wholesale_cost_cents=args.wholesale_cents, unit=args.unit or "",
        rule=args.rule, rule_value=args.value,
    )
    print(c("✓", "32") + f" {r.get('offering_key', '')}: {r.get('rule', '')}={r.get('rule_value', 0)} → "
          f"resale {_fmt_cents(r.get('resale_price_cents', 0))}")
    return 0


def cmd_billing_quote(args: argparse.Namespace) -> int:
    r = panel.client().billing_quote(args.offering, wholesale_cents=args.wholesale_cents)
    print(f"{c(r.get('offering_key', ''), '1;36')}  wholesale {_fmt_cents(r.get('wholesale_cost_cents', 0))} → "
          f"resale {c(_fmt_cents(r.get('resale_price_cents', 0)), '1;32')}  "
          f"(margin {_fmt_cents(r.get('margin_cents', 0))}, {r.get('rule', '')} {r.get('rule_value', 0)})")
    return 0


def cmd_billing_charges(args: argparse.Namespace) -> int:
    rows = panel.client().billing_charges()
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
    data = panel.client().audit(
        limit=args.limit, action=args.action or "", actor=args.actor or "", account=args.account or ""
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


def cmd_infra_list(args: argparse.Namespace) -> int:
    rows = panel.client().infra_servers()
    if not isinstance(rows, list) or not rows:
        print(c("no infra servers (or Hetzner not configured)", "90"))
        return 0
    for s in rows:
        state = c(s.get("status", ""), "32" if s.get("status") == "running" else "33")
        print(f"{c(str(s.get('id', '')), '1;36')}  {s.get('name', '')}  {s.get('server_type', '')}@{s.get('location', '')}  {s.get('ipv4', '')}  [{state}]")
    return 0


def cmd_infra_provision(args: argparse.Namespace) -> int:
    role = getattr(args, "role", "docker") or "docker"
    result = panel.client().infra_provision(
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
    panel.client().infra_destroy(args.server_id)
    print(c("✓", "32") + f" server {args.server_id} deleted (billing stops)")
    return 0


def add_to(commands: Any) -> None:
    plugins = commands.add_parser(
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

    billing = commands.add_parser("billing", help="reseller pricing + charge ledger").add_subparsers(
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

    sp = commands.add_parser("audit", help="platform audit log (platform-admin)")
    sp.add_argument("--limit", type=int, default=50, help="max events (1-200)")
    sp.add_argument("--action", help="filter by action substring, e.g. tenant.approve")
    sp.add_argument("--actor", help="filter by actor email substring")
    sp.add_argument("--account", help="only one account's: words of its name or address")
    sp.add_argument("--csv", action="store_true", help="output CSV (for export/piping)")
    sp.set_defaults(func=cmd_audit)

    infra = commands.add_parser("infra", help="own infrastructure (Hetzner, platform-admin)").add_subparsers(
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
