"""A team, its people and how they sign in."""

import argparse
from typing import Any
from urllib.parse import urlsplit

from tetra_cli import panel
from tetra_cli.client import TetraClient
from tetra_cli.output import c, die, print_table, status_color


def _ai_apps_note(member: dict) -> str:
    count = member.get("ai_apps") or 0
    return c(f"  {count} AI app{'' if count == 1 else 's'}", "90") if count else ""


def _reach_words(reach: dict | None) -> str:
    """What somebody can reach. Nothing for everything, which most people have."""
    if not reach:
        return ""
    if reach.get("everything"):
        return c("  looks after mail", "90") if reach.get("looks_after_mail") else ""
    given = [
        f"{p['project']} ({', '.join(w for w in ('look', 'mail') if p.get(w))})" for p in reach.get("projects") or []
    ]
    return c(f"  only {', '.join(given)}" if given else "  no projects yet", "90")


def _asked_reach(args: argparse.Namespace) -> dict:
    """From ``--look`` and ``--mail``, each of which can be given several times."""
    look, mail = args.look or [], args.mail or []
    return {
        "everything": False,
        "projects": [
            {"project": slug, "look": slug in look, "mail": slug in mail} for slug in dict.fromkeys([*look, *mail])
        ],
    }


def _add_reach_options(sp: argparse.ArgumentParser) -> None:
    sp.add_argument("--look", action="append", metavar="PROJECT", help="a project they can look at; repeat for more")
    sp.add_argument("--mail", action="append", metavar="PROJECT", help="a project whose mail they look after")


def cmd_team_reach(args: argparse.Namespace) -> int:
    if args.everything and (args.look or args.mail):
        return die("use --everything alone: it already includes every project")
    if args.all_mail and not args.everything:
        return die("--all-mail goes with --everything; use --mail PROJECT for the mail of one project")
    client = panel.client()
    members = client.team()["members"]
    wanted = args.member.lower()
    member = next((m for m in members if m.get("email", "").lower() == wanted), None)
    member_id = member["id"] if member else panel.whole_id(args.member, "member", lambda: members)
    if not (args.everything or args.look or args.mail or args.nothing):
        found = member or next((m for m in members if m["id"] == member_id), {})
        print(f"{found.get('email', args.member)}:{_reach_words(found.get('reach')) or '  everything'}")
        return 0
    asked = {"everything": True, "looks_after_mail": args.all_mail} if args.everything else _asked_reach(args)
    r = client.team_reach(member_id, asked)
    if not isinstance(r, dict):
        return die("could not change what they can reach")
    now = r.get("member") or {}
    print(c("✓", "32") + f" {now.get('email', args.member)}:{_reach_words(now.get('reach')) or '  everything'}")
    if r.get("pushes_off"):
        print(f"  A push no longer deploys {', '.join(r['pushes_off'])}: they had set that up. Turn it on again yourself.")
    if r.get("pushes_unknown"):
        print(f"  Nobody knows who set up pushes for {', '.join(r['pushes_unknown'])}. Set them up again if it was them.")
    if r.get("notices_off"):
        print(f"  No longer told of every project: {', '.join(r['notices_off'])}. They had set those notices up.")
    if r.get("notices_unknown"):
        print(f"  Nobody knows who set up the notices {', '.join(r['notices_unknown'])}. Remove them if it was them.")
    return 0


def cmd_team_list(args: argparse.Namespace) -> int:
    data = panel.client().team()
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
              f"{c(role, tint)}{state}{_reach_words(m.get('reach'))}{_ai_apps_note(m)}")
    if invites:
        print(c("pending invites", "1"))
        for i in invites:
            print(f"  {c(i.get('id', '')[:8], '1;36')}  {i.get('email', '')}  "
                  f"{c(i.get('role', ''), '35')}  {c('pending', '33')}{_reach_words(i.get('reach'))}")
    return 0


def cmd_team_invite(args: argparse.Namespace) -> int:
    client = panel.client()
    reach = _asked_reach(args) if args.look or args.mail else None
    r = client.team_invite(args.email, role=args.role, reach=reach)
    if not isinstance(r, dict) or not r.get("token"):
        return die("could not create invite")
    print(c("✓ invite created", "1;32") + f"  {args.email} ({args.role})")
    if r.get("emailed"):
        print(f"  An invitation is on its way to {args.email}. You can also send the link yourself:")
    else:
        print("  share this link (redeemed in the console):")
    print_link(client, r.get("accept_url", ""))
    return 0


def cmd_team_revoke(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = panel.whole_id(args.invite_id, "invite", lambda: client.team()["invites"])
    client.team_revoke(wanted)
    print(c("✓", "32") + f" invite {args.invite_id} revoked")
    return 0


def cmd_team_role(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = panel.whole_id(args.member_id, "member", lambda: client.team()["members"])
    r = client.team_role(wanted, args.role)
    if not isinstance(r, dict):
        return die("could not change role")
    print(c("✓", "32") + f" {r.get('email', args.member_id)} is now {c(r.get('role', ''), '36')}")
    return 0


def cmd_team_remove(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = panel.whole_id(args.member_id, "member", lambda: client.team()["members"])
    r = client.team_remove(wanted)
    if not isinstance(r, dict):
        return die("could not remove member")
    print(c("✓", "32") + f" {r.get('email', args.member_id)} removed (deactivated)")
    return 0


def cmd_team_disconnect_ai(args: argparse.Namespace) -> int:
    client = panel.client()
    wanted = panel.whole_id(args.member_id, "member", lambda: client.team()["members"])
    count = client.team_disconnect_ai(wanted).get("disconnected", 0)
    print(c("✓", "32") + f" disconnected {count} AI app{'' if count == 1 else 's'}")
    return 0


def cmd_team_activity(args: argparse.Namespace) -> int:
    data = panel.client().team_activity(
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
    r = panel.client().team_rename(args.name)
    if not isinstance(r, dict):
        return die("could not rename the team")
    print(c("✓", "32") + f" the team is now {c(r.get('name', ''), '36')}")
    return 0


def cmd_sso_show(args: argparse.Namespace) -> int:
    r = panel.client().sso_get()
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
    chosen = r.get("new_people_reach") == "chosen"
    print(f"  reach    {'only the projects an owner gives them' if chosen else 'everything'}")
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
    if args.new_people:
        body["new_people_reach"] = args.new_people
    r = panel.client().sso_set(body)
    if not isinstance(r, dict):
        return die("could not save SSO config")
    print(c("✓ SSO config saved", "1;32") + f"  ({'enabled' if r.get('enabled') else 'disabled'})")
    return 0


def cmd_sso_disable(args: argparse.Namespace) -> int:
    panel.client().sso_delete()
    print(c("✓", "32") + " SSO config removed")
    return 0


def print_link(client: TetraClient, path: str) -> None:
    """The panel gives only the path. Its own address is the console's too, unless this is the
    computer it runs on."""
    here = urlsplit(client.base).hostname in {"127.0.0.1", "localhost", "::1"}
    print("  " + c(path if here else client.base + path, "36"))
    print("  It works once, for 14 days, and isn't shown again."
          + (" Put your console's address in front of it." if here else ""))


def cmd_teams(args: argparse.Namespace) -> int:
    client = panel.client()
    if args.team:
        t = client.team_detail(args.team)
        counts = t.get("counts", {})
        print(f"{c(t.get('name', ''), '1')}  ({t.get('slug', '')})  {status_color(t.get('status', ''))}")
        print(f"  projects {counts.get('projects', 0)} · environments {counts.get('environments', 0)}"
              f" · apps {counts.get('apps', 0)} · members {counts.get('members', 0)}")
        return 0
    print_table(["SLUG", "NAME", "ID"], [[t["slug"], t["name"], t["id"]] for t in client.teams()])
    return 0


def add_to(commands: Any) -> None:
    team = commands.add_parser(
        "team", help="team & access — invite members, manage roles"
    ).add_subparsers(dest="team_cmd", required=True)
    team.add_parser("list", help="list members + pending invites").set_defaults(func=cmd_team_list)
    sp = team.add_parser("invite", help="invite a teammate by email (returns a share link)")
    sp.add_argument("email")
    sp.add_argument("--role", default="member", choices=["member", "admin"])
    _add_reach_options(sp)
    sp.set_defaults(func=cmd_team_invite)
    sp = team.add_parser("reach", help="what a member can reach: everything, or only some projects (owners)")
    sp.add_argument("member", help="their email, or the id from `tetra team list`")
    sp.add_argument("--everything", action="store_true", help="all projects, as their role allows")
    sp.add_argument("--all-mail", action="store_true", help="with --everything: they also change mailboxes and forwarding")
    sp.add_argument("--nothing", action="store_true", help="take every project away")
    _add_reach_options(sp)
    sp.set_defaults(func=cmd_team_reach)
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

    sp = commands.add_parser("teams", help="list the teams you can see, or show one")
    sp.add_argument("team", nargs="?", help="team slug or id")
    sp.set_defaults(func=cmd_teams)

    sso = commands.add_parser(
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
    sp.add_argument("--new-people", choices=["all", "chosen"], dest="new_people",
                    help="what new members reach: everything, or nothing until an owner gives them projects")
    sp.add_argument("--disabled", action="store_true", help="save but keep SSO disabled")
    sp.set_defaults(func=cmd_sso_set)
    sso.add_parser("disable", help="remove the SSO config").set_defaults(func=cmd_sso_disable)
