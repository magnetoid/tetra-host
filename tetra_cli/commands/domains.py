"""Domains of apps, and DNS."""

import argparse
import json
import sys
from typing import Any, TextIO

from tetra_cli import panel
from tetra_cli.client import TetraClient, TetraError
from tetra_cli.output import c, die, print_table, status_color


def _say_not_connected(data: dict, file: TextIO | None = None) -> list[str]:
    """Names the providers behind an answer that aren't connected. Returns the states of those."""
    away = [p for p in data.get("providers", []) if p.get("status") != "connected"]
    for p in away:
        reason = p.get("detail", "") or p.get("status", "")
        print(c(f"! {p.get('name', '')}: {reason}", "33"), file=file)
    return [p.get("status", "") for p in away]


def cmd_dns_zones(args: argparse.Namespace) -> int:
    data = panel.client().dns()
    if away := _say_not_connected(data, sys.stderr):
        return int("degraded" in away)
    rows = [[z["id"], z["name"], status_color(z.get("status", "")), z.get("account_name", "")]
            for z in data.get("zones", [])]
    print_table(["ZONE ID", "NAME", "STATUS", "ACCOUNT"], rows)
    return 0


def cmd_dns_records(args: argparse.Namespace) -> int:
    data = panel.client().dns(zone=args.zone)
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
    panel.client().dns_add(
        args.zone, args.type, args.name, args.content, ttl=args.ttl, proxied=args.proxied,
        priority=_priority(args.type, args.priority),
    )
    print(c("✓", "32") + f" {args.type} {args.name} -> {args.content}")
    return 0


def cmd_dns_edit(args: argparse.Namespace) -> int:
    """The panel replaces the whole record, so what wasn't given is taken from it as it is now."""
    client = panel.client()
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
    panel.client().dns_rm(args.zone, args.record)
    print(c("✓", "32") + f" deleted {args.record}")
    return 0


def _print_accounts(data: dict) -> None:
    rows = [[a["id"], a["name"], str(a["domains"]), "?" if a["in_use"] is None else str(a["in_use"]), c("on", "32") if a["on"] else "off"]
            for a in data.get("accounts", [])]
    print_table(["ACCOUNT ID", "NAME", "DOMAINS", "IN USE", ""], rows)


def cmd_dns_accounts(args: argparse.Namespace) -> int:
    client = panel.client()
    data = client.cloudflare_accounts()
    if not data.get("configured"):
        return die("Cloudflare isn't connected to this panel")
    if args.switch:
        if not args.account:
            return die(f"which account? tetra dns accounts {args.switch} ACCOUNT")
        wanted = args.account.lower()
        found = [a for a in data["accounts"] if wanted in (a["id"].lower(), a["name"].lower())]
        if len(found) != 1:
            return die(f"{'several accounts are' if found else 'no account is'} called {args.account}. See: tetra dns accounts")
        data = client.switch_cloudflare_account(found[0]["id"], args.switch == "on")
    _print_accounts(data)
    return 0


def cmd_dns_export(args: argparse.Namespace) -> int:
    data = panel.client().dns_export(args.zone)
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
    result = panel.client().dns_import(args.zone, bind)
    print(c("✓", "32") + " " + str(result.get("message", "records imported") if isinstance(result, dict) else "records imported"))
    return 0


def cmd_domains_list(args: argparse.Namespace) -> int:
    client = panel.client()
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
        return panel.only_id(domains, name, "domain")
    raise TetraError(f"No domain '{wanted}'. See: tetra domains list")


def cmd_domains_check(args: argparse.Namespace) -> int:
    client = panel.client()
    print(_address_line(client.domain_verify(_find_domain(client, args.hostname))))
    return 0


def cmd_domains_overview(args: argparse.Namespace) -> int:
    data = panel.client().domains_overview()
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
    d = panel.client().domain_add(args.project, args.hostname)
    print(c("✓ domain claimed", "1;32") + f"  {d.get('hostname', '')}")
    print(f"Publish these DNS records, then run: tetra domains check {d.get('hostname', '')}")
    print(f"  TXT   {d.get('txt_name', '')}  \"{d.get('txt_value', '')}\"")
    print(f"  CNAME {d.get('hostname', '')}  →  {d.get('cname_target', '')}")
    return 0


def cmd_domains_verify(args: argparse.Namespace) -> int:
    client = panel.client()
    d = client.domain_verify(_find_domain(client, args.domain_id))
    print(c("✓ verified", "1;32") + f"  {_address_line(d)}")
    return 0


def cmd_domains_rm(args: argparse.Namespace) -> int:
    client = panel.client()
    gone = client.domain_rm(_find_domain(client, args.domain_id))
    print(c("✓", "32") + f" {gone.get('message') or 'removed domain'}")
    return 0


def add_to(commands: Any) -> None:
    domains = commands.add_parser("domains", help="custom domains for native apps").add_subparsers(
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

    dns = commands.add_parser("dns", help="manage DNS").add_subparsers(dest="dns_cmd", required=True)
    dns.add_parser("zones", help="list zones").set_defaults(func=cmd_dns_zones)
    sp = dns.add_parser("accounts", help="platform admins: which Cloudflare accounts the panel uses")
    sp.add_argument("switch", nargs="?", choices=["on", "off"])
    sp.add_argument("account", nargs="?", help="its name or id")
    sp.set_defaults(func=cmd_dns_accounts)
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
