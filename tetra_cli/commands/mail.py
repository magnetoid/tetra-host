"""Mail of domains, and the email that the panel sends."""

import argparse
import getpass
import sys
from typing import Any

from tetra_cli import panel
from tetra_cli.output import c, die, print_table, size_text, status_color, utc_minute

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
    _print_panel_mail(panel.client().panel_mail())
    return 0


def cmd_panel_mail_set(args: argparse.Namespace) -> int:
    client = panel.client()
    setup = {name: value for name, value in client.panel_mail().items() if name in _MAIL_FIELDS}
    for name in _MAIL_FIELDS:
        if getattr(args, name) is not None:
            setup[name] = getattr(args, name)
    # Never an argument: it would stay in the shell's history.
    setup["password"] = getpass.getpass("SMTP password: ") if args.password else ""
    _print_panel_mail(client.set_panel_mail(setup))
    return 0


def cmd_panel_mail_test(args: argparse.Namespace) -> int:
    result = panel.client().test_panel_mail()
    if not result["sent"]:
        return die(f"the test message wasn't sent: {result['answer']}")
    print(c("✓", "32") + " a test message is on its way to your address")
    return 0


def cmd_panel_mail_log(args: argparse.Namespace) -> int:
    messages = panel.client().panel_mail_log()["messages"]
    if not messages:
        print("Nothing was sent yet.")
        return 0
    print_table(["WHEN", "TO", "WHAT", "STATE", "TRIES", "THE SERVER SAID"], [
        [utc_minute(m["created_at"]), m["to_address"], m["kind"], status_color(m["status"]), str(m["tries"]),
         m["last_error"]]
        for m in messages
    ])
    return 0


def cmd_mail(args: argparse.Namespace) -> int:
    data = panel.client().mail(refresh=getattr(args, "refresh", False))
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
    body = panel.client().create_mail_domain(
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
    result = panel.client().delete_mail_domain(args.domain)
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
    answer = panel.client().create_mailbox(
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
    panel.client().delete_mailbox(args.username)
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
    result = panel.client().edit_mailbox(
        args.username, quota_mb=args.quota_mb, name=args.name, active=active, password=password
    )
    print(c("✓", "32") + f" {result.get('message', 'mailbox updated')}")
    _print_made_password(args.username, result)
    return 0


def cmd_mail_backups(args: argparse.Namespace) -> int:
    client = panel.client()
    if args.deleted:
        gone = client.mail_domain_backups(args.deleted)["deleted"]
        if not gone:
            print(f"no deleted mailbox of {args.deleted} is in a backup")
            return 0
        print_table(["ADDRESS", "LAST BACKUP (UTC)"], [[g["address"], utc_minute(g["last_at"])] for g in gone])
        return 0
    if not args.address:
        return die("say which mailbox, or --deleted DOMAIN")
    seen = client.mailbox_backups(args.address)
    if not seen["backups"]:
        print(f"{args.address} isn't backed up yet" if seen["ready"] else "mail isn't backed up yet")
    else:
        print_table(
            ["ID", "MADE (UTC)", "MESSAGES", "SIZE", "HERE", "OFF THE SERVER"],
            [[b["id"][:8], utc_minute(b["created_at"]), str(b["messages"]), size_text(b["bytes"]),
              "yes" if b["here"] else "no", "yes" if b["away"] else "no"] for b in seen["backups"]],
        )
    if seen["restores"]:
        print(c("\nBrought back", "1"))
        print_table(
            ["FROM (UTC)", "FOLDER", "STATUS", "MESSAGES", "NOTE"],
            [[utc_minute(r["backup_at"]) if r["backup_at"] else "backup deleted", r["folder"], status_color(r["status"]),
              str(r["messages"]) if r["messages"] is not None else "not known" if r["status"] == "ok" else "",
              r["error"]] for r in seen["restores"]],
        )
    return 0


def cmd_mail_restore(args: argparse.Namespace) -> int:
    client = panel.client()
    backups = client.mailbox_backups(args.address)["backups"]
    backup_id = panel.only_id(backups, args.backup, "backup")
    made = next(b["created_at"] for b in backups if b["id"] == backup_id)
    print(
        f"This puts the mail of {args.address} from {utc_minute(made)} UTC into a new folder.\n"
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
    d = panel.client().mail_domain(args.domain)
    print(c(d.get("domain", args.domain), "1") + ("" if d.get("active") else c(" (inactive)", "90")))
    if d.get("usage"):
        print(_usage_line(d["usage"]))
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
    client = panel.client()
    if args.fix:
        _print_mail_dns_report(client.add_mail_records(args.domain))
        return 0
    _print_records(client.mail_domain(args.domain).get("records", []))
    return 0


def cmd_mail_usage(args: argparse.Namespace) -> int:
    print(_usage_line(panel.client().mail_usage()))
    return 0


def cmd_mail_apppw_list(args: argparse.Namespace) -> int:
    items = panel.client().list_app_passwords(args.username)
    if not items:
        print("No app passwords.")
        return 0
    for item in items:
        state = "" if item.get("active") else c(" (inactive)", "90")
        print(f"  [{item.get('id')}] {item.get('name')}{state}")
    return 0


def cmd_mail_apppw_add(args: argparse.Namespace) -> int:
    body = panel.client().create_app_password(args.username, app_name=args.name)
    print(c("✓", "32") + f" app password '{body.get('app_name')}' created")
    print(c("  Shown once — store it now:", "1"))
    print(c(f"  {body.get('password')}", "36"))
    return 0


def cmd_mail_apppw_rm(args: argparse.Namespace) -> int:
    if not args.yes:
        print("Refusing to delete without --yes.")
        return 1
    panel.client().delete_app_password(args.username, args.app_passwd_id)
    print(c("✓", "32") + f" app password {args.app_passwd_id} deleted")
    return 0


def cmd_mail_quarantine(args: argparse.Namespace) -> int:
    items = panel.client().mail_quarantine(getattr(args, "domain", None))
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
    panel.client().quarantine_action(args.ids, action="release")
    print(c("✓", "32") + f" released {len(args.ids)} item(s)")
    return 0


def cmd_mail_quarantine_rm(args: argparse.Namespace) -> int:
    if not args.yes:
        print("Refusing to delete without --yes.")
        return 1
    panel.client().quarantine_delete(args.ids)
    print(c("✓", "32") + f" deleted {len(args.ids)} item(s)")
    return 0


def cmd_mail_aliases(args: argparse.Namespace) -> int:
    aliases = panel.client().mail_aliases(refresh=getattr(args, "refresh", False))
    if not aliases:
        print("No aliases.")
        return 0
    for alias in aliases:
        state = "" if alias.get("active") else c(" (inactive)", "90")
        print(f"  [{alias.get('id')}] {alias.get('address')} → {alias.get('goto')}{state}")
    return 0


def cmd_mail_alias_add(args: argparse.Namespace) -> int:
    panel.client().create_mail_alias(args.address, args.goto)
    print(c("✓", "32") + f" alias {args.address} → {args.goto}")
    return 0


def cmd_mail_alias_rm(args: argparse.Namespace) -> int:
    if not args.yes:
        print("Refusing to delete without --yes.")
        return 1
    panel.client().delete_mail_alias(args.alias_id)
    print(c("✓", "32") + f" alias {args.alias_id} deleted")
    return 0


def cmd_mail_dkim(args: argparse.Namespace) -> int:
    body = panel.client().mail_dkim(args.domain)
    if not body.get("dkim_txt"):
        print("No DKIM key published for this domain yet.")
        return 1
    print(f"{body['dkim_name']}  TXT")
    print(body["dkim_txt"])
    return 0


def cmd_mail_relayhost_list(args: argparse.Namespace) -> int:
    hosts = panel.client().list_mail_relayhosts()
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
    body = panel.client().create_mail_relayhost(args.hostname, args.username, password)
    rid = body.get("relayhost_id", 0)
    print(c("✓", "32") + (f" relayhost created (id {rid})" if rid else " relayhost created"))
    if rid:
        print(c(f"  set MAIL_DEFAULT_RELAYHOST_ID={rid} to auto-assign it to new domains", "90"))
    return 0


def add_to(commands: Any) -> None:
    mail_parser = commands.add_parser("mail", help="manage mail (Mailcow)")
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

    panel_mail = commands.add_parser(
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
