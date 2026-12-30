"""Every account and its plan (platform admins)."""

import argparse
from typing import Any

from tetra_cli import panel
from tetra_cli.client import TetraClient, TetraError
from tetra_cli.commands.team import print_link
from tetra_cli.output import c, die, print_table, status_color, utc_minute
from tetra_cli.service_words import problem_line


def cmd_plans_list(args: argparse.Namespace) -> int:
    plans = panel.client().plans(include_archived=args.include_archived)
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
    plan = panel.client().plan_create(**fields)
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
    plan = panel.client().plan_update(args.plan_id, **fields)
    print(c("✓", "32") + f" plan {args.plan_id} updated")
    if isinstance(plan, dict) and plan.get("name"):
        print(c(f"  name={plan['name']}", "90"))
    return 0


def cmd_plans_archive(args: argparse.Namespace) -> int:
    panel.client().plan_archive(args.plan_id)
    print(c("✓", "32") + f" plan {args.plan_id} archived")
    return 0


def cmd_tenants_list(args: argparse.Namespace) -> int:
    tenants = panel.client().tenants()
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
    result = panel.client().tenant_action(args.slug, action)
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
        team = panel.client().tenant_plan(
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


def _print_owner_link(client: TetraClient, link: dict) -> None:
    if link.get("emailed"):
        print(f"  An invitation is on its way to {link['email']}. You can also send the link yourself:")
    else:
        print(f"  Send this link to {link['email']}:")
    print_link(client, link["accept_url"])


def cmd_accounts_list(args: argparse.Namespace) -> int:
    print_table(
        ["ACCOUNT", "NAME", "OWNER", "PLAN", "STATE", "PEOPLE", "PROJECTS", "LAST SIGN-IN"],
        [
            [a["slug"], a["name"], _owner_names(a), a["plan_key"], status_color(a["status"]),
             str(a["people"]), str(a["projects"]), utc_minute(a["last_sign_in"])]
            for a in panel.client().accounts()
        ],
    )
    return 0


def cmd_accounts_show(args: argparse.Namespace) -> int:
    account = panel.client().account(args.slug)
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
         utc_minute(p["last_sign_in"])]
        for p in account["team"]
    ])
    if account["invites"]:
        print(c("invited", "1"))
        print_table(["EMAIL", "ROLE", "LINK WORKS"], [
            [i["email"], i["role"], f"until {utc_minute(i['expires_at'])}"] for i in account["invites"]
        ])
    if account["project_list"]:
        print(c("projects", "1"))
        print_table(["PROJECT", "ADDRESS", "STATE"], [
            [p["name"], p["address"] or "", status_color(p["state"])] for p in account["project_list"]
        ])
        for p in account["project_list"]:
            for problem in p.get("problems", []):
                print(c(f"  {p['name']}, {problem['service']}: {problem_line(problem)}", "31"))
    return 0


def cmd_accounts_new(args: argparse.Namespace) -> int:
    client = panel.client()
    made = client.create_account(args.name, args.owner, args.plan)
    print(c("✓", "32") + f" account {made['account']['slug']} made")
    _print_owner_link(client, made["link"])
    return 0


def cmd_accounts_owner_link(args: argparse.Namespace) -> int:
    client = panel.client()
    _print_owner_link(client, client.account_owner_link(args.slug, args.email))
    return 0


def cmd_accounts_cancel_link(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = args.email.strip().lower()
    invites = client.account(args.slug)["invites"]
    invite = next((i for i in invites if i["email"] == wanted), None)
    if invite is None:
        return die(f"there is no link for {wanted} in {args.slug}")
    client.account_cancel_link(args.slug, invite["id"])
    print(c("✓", "32") + f" the link for {wanted} no longer works")
    return 0


def cmd_admin_overview(args: argparse.Namespace) -> int:
    data = panel.client().admin_overview()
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


def add_to(commands: Any) -> None:
    accounts = commands.add_parser(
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

    tenants = commands.add_parser("tenants", help="manage tenants (platform-admin)").add_subparsers(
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

    admin = commands.add_parser("admin", help="platform operator tools (platform-admin)").add_subparsers(
        dest="admin_cmd", required=True
    )
    admin.add_parser(
        "overview", help="platform command center: counts, pending approvals, recent activity"
    ).set_defaults(func=cmd_admin_overview)

    plans = commands.add_parser("plans", help="manage subscription plans (platform-admin)").add_subparsers(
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
