"""AI apps that use the panel."""

import argparse
from typing import Any

from tetra_cli import panel
from tetra_cli.output import c, die


def cmd_mcp_serve(args: argparse.Namespace) -> int:
    from tetra_cli.mcp import serve_stdio

    serve_stdio(panel.client(), allow_writes=args.allow_writes)
    return 0


def cmd_mcp_keys(args: argparse.Namespace) -> int:
    data = panel.client().ai_apps()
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
    made = panel.client().ai_app_connect(
        args.name, changes=args.allow_changes, days=args.days
    )
    print(c("✓", "32") + f" made a key for {made['name']}")
    print(f"  address  {c(made['address'], '36')}")
    print(f"  key      {c(made['secret'], '1;36')}")
    print(c("  save the key now: it is shown only once, and works only at this address", "1;33"))
    return 0


def cmd_mcp_disconnect(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = args.name.casefold()
    keys = client.ai_apps().get("keys") or []
    found = next((key for key in keys if key["name"].casefold() == wanted), None)
    if found is None:
        return die(f"no AI app called {args.name}. See them with: tetra mcp keys")
    client.ai_app_disconnect(found["id"])
    print(c("✓", "32") + f" {found['name']} is disconnected")
    return 0


def add_to(commands: Any) -> None:
    mcp = commands.add_parser(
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
