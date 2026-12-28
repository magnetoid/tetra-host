"""Domains, DNS and mail."""

from typing import Any

from tetra_cli.tools.arguments import CONFIRM, project_arg, schema

TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_domains",
        "description": (
            "Custom domains with the DNS records to set, whether each opens its app "
            "(state: waiting, connecting or live) and what is missing (reason)."
        ),
        "inputSchema": schema(project_arg("Optional app/project filter")),
        "write": False,
        "handler": lambda c, a: c.domains(project=a.get("project")),
    },
    {
        "name": "domains_overview",
        "description": (
            "Every domain the account owns, joined by apex: its DNS zone, mail domains and "
            "the hostnames routed to services (with project/environment)."
        ),
        "inputSchema": schema(),
        "write": False,
        "handler": lambda c, a: c.domains_overview(),
    },
    {
        "name": "dns_records",
        "description": (
            "The account's DNS zones, and the records of one of them, each with what it is for and the "
            "page of the console that manages it. Without a zone id: those of the first zone."
        ),
        "inputSchema": schema(
            {"zone": {"type": "string", "description": "The zone's id, as this tool lists them"}}
        ),
        "write": False,
        "handler": lambda c, a: c.dns(a.get("zone")),
    },
    {
        "name": "mail_overview",
        "description": "List the tenant's mail domains and mailboxes (Mailcow inventory).",
        "inputSchema": schema(),
        "write": False,
        "handler": lambda c, a: c.mail(),
    },
    {
        "name": "mail_domain",
        "description": (
            "One mail domain: its mailboxes and aliases, its DNS records checked against what mail "
            "needs, what the plan allows, and the webmail and IMAP/SMTP settings for people."
        ),
        "inputSchema": schema(
            {"domain": {"type": "string", "description": "Mail domain"}}, ["domain"]
        ),
        "write": False,
        "handler": lambda c, a: c.mail_domain(a["domain"]),
    },
    {
        "name": "mail_records",
        "description": (
            "Check a mail domain's MX, SPF, DKIM and DMARC records: each is ok, missing, "
            "different or unknown, with the value wanted and the values found."
        ),
        "inputSchema": schema(
            {"domain": {"type": "string", "description": "Mail domain"}}, ["domain"]
        ),
        "write": False,
        "handler": lambda c, a: {"domain": a["domain"], "records": c.mail_domain(a["domain"]).get("records", [])},
    },
    {
        "name": "list_mail_aliases",
        "description": "List the tenant's mail aliases.",
        "inputSchema": schema(),
        "write": False,
        "handler": lambda c, a: c.mail_aliases(),
    },
    {
        "name": "get_mail_dkim",
        "description": "Get the DKIM DNS record (name + TXT content) for a mail domain.",
        "inputSchema": schema(
            {"domain": {"type": "string", "description": "Mail domain"}}, ["domain"]
        ),
        "write": False,
        "handler": lambda c, a: c.mail_dkim(a["domain"]),
    },
    {
        "name": "create_mail_domain",
        "description": "Create a mail domain — provisions DKIM and MX/SPF/DMARC DNS automatically.",
        "inputSchema": schema(
            {
                "domain": {"type": "string", "description": "Fully qualified mail domain"},
                "description": {"type": "string"},
                **CONFIRM,
            },
            ["domain", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.create_mail_domain(
            a["domain"], description=str(a.get("description", ""))
        ),
    },
    {
        "name": "delete_mail_domain",
        "description": "Delete a mail domain and unregister its mailboxes (DNS records are kept).",
        "inputSchema": schema(
            {"domain": {"type": "string", "description": "Mail domain"}, **CONFIRM},
            ["domain", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.delete_mail_domain(a["domain"]),
    },
    {
        "name": "create_mail_alias",
        "description": "Create a mail alias (address → goto) on a domain the tenant owns.",
        "inputSchema": schema(
            {
                "address": {"type": "string", "description": "Alias address (or @domain catchall)"},
                "goto": {"type": "string", "description": "Destination address(es), comma-separated"},
                **CONFIRM,
            },
            ["address", "goto", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.create_mail_alias(a["address"], a["goto"]),
    },
    {
        "name": "delete_mail_alias",
        "description": "Delete a mail alias by id.",
        "inputSchema": schema(
            {"alias_id": {"type": "integer", "description": "Alias id"}, **CONFIRM},
            ["alias_id", "confirm"],
        ),
        "write": True,
        "handler": lambda c, a: c.delete_mail_alias(int(a["alias_id"])),
    },
    # Mailbox creation is deliberately NOT exposed over MCP: it would put a mailbox
    # password into the model's context/transcript. Use `tetra mail mailbox add`.
]
