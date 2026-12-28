"""Signing in, your own profile and your keys."""

import argparse
import base64
import getpass
import os
import socket
import sys
from datetime import datetime
from typing import Any

import httpx

from tetra_cli import panel
from tetra_cli.client import TetraClient, TetraError
from tetra_cli.config import load_config, save_config, saved_key
from tetra_cli.output import c, die

# How long a computer stays signed in, and what the panel says to a sign-in it no longer takes.
LOGIN_DAYS = 90
_PICTURES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".webp": "webp"}


def cmd_login(args: argparse.Namespace) -> int:
    cfg = load_config()
    url = (args.url or cfg["url"]).rstrip("/")
    email = args.email or input("Email: ").strip()
    password = args.password or getpass.getpass("Password: ")
    client = panel.TetraClient(url)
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
    if before_id and not _end_key(panel.TetraClient(before_url, before_key), before_id):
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
    ended = not key_id or _end_key(panel.TetraClient(url, key), key_id)
    save_config(url or load_config()["url"], "")
    if not ended:
        return die(
            "signed out here, but the panel didn't answer, so the key still works. "
            "End it in the panel, on your profile under API keys."
        )
    print(c("✓", "32") + " signed out")
    return 0


def cmd_whoami(args: argparse.Namespace) -> int:
    admin = panel.client().me()
    print(f"{admin.get('full_name')} <{admin.get('email')}>  tenant={admin.get('tenant_slug')}")
    return 0


def cmd_account(args: argparse.Namespace) -> int:
    a = panel.client().me()
    print(f"{c('name', '90')}    {a.get('full_name', '')}")
    print(f"{c('email', '90')}   {a.get('email', '')}")
    print(f"{c('role', '90')}    {a.get('role', '')}")
    print(f"{c('tenant', '90')}  {a.get('tenant_name', '')} ({a.get('tenant_slug', '')})")
    if a.get("last_login_at"):
        print(f"{c('last sign-in', '90')}  {a['last_login_at'][:16].replace('T', ' ')}")
    return 0


def cmd_account_update(args: argparse.Namespace) -> int:
    current = panel.client().me()
    full_name = args.name if args.name is not None else current.get("full_name", "")
    email = args.email if args.email is not None else current.get("email", "")
    # You sign in with it, so another one needs your password.
    other = email.strip().lower() != current.get("email", "")
    password = getpass.getpass("Current password: ") if other else ""
    a = panel.client().account_update(full_name, email, password)
    print(c("✓", "32") + f" account updated: {a.get('full_name', '')} <{a.get('email', '')}>")
    return 0


def cmd_account_photo(args: argparse.Namespace) -> int:
    if args.remove:
        panel.client().account_photo("")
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
    panel.client().account_photo(f"data:image/{kind};base64,{data}")
    print(c("✓", "32") + " photo changed")
    return 0


def cmd_account_password(args: argparse.Namespace) -> int:
    current = getpass.getpass("Current password: ")
    new = getpass.getpass("New password (min 10 chars): ")
    confirm = getpass.getpass("Confirm new password: ")
    if new != confirm:
        print(c("passwords do not match", "31"))
        return 1
    client = panel.client()
    token = client.account_password(current, new).get("token")
    # A computer that holds a sign-in and no key: the old one has just ended.
    if token and saved_key()[1] == client.token:
        save_config(client.base, token)
    print(c("✓", "32") + " password changed")
    print("  You're signed out on every other device. API keys keep working until you end them.")
    return 0


def cmd_tokens_list(args: argparse.Namespace) -> int:
    rows = panel.client().list_tokens()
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
    result = panel.client().create_token(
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
    client = panel.client()
    wanted = panel.whole_id(args.token_id, "token", client.list_tokens)
    client.revoke_token(wanted)
    print(c("✓", "32") + f" revoked token {args.token_id[:8]}")
    return 0


def cmd_2fa_status(args: argparse.Namespace) -> int:
    status = panel.client().two_factor_status()
    if status.get("enabled"):
        left = status.get("backup_codes_remaining", 0)
        print(c("✓ two-factor authentication is ENABLED", "32") + c(f"  ({left} backup codes left)", "90"))
    else:
        print(c("two-factor authentication is disabled", "90"))
    return 0


def cmd_2fa_enable(args: argparse.Namespace) -> int:
    client = panel.client()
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
    panel.client().two_factor_disable(password)
    print(c("✓", "32") + " two-factor authentication disabled")
    return 0


def add_to(commands: Any) -> None:
    sp = commands.add_parser("login", help="sign this computer in for 90 days, with a key of its own")
    sp.add_argument("--url")
    sp.add_argument("--email")
    sp.add_argument("--password")
    sp.add_argument("--code", help="two-factor authentication code (if 2FA is enabled)")
    sp.set_defaults(func=cmd_login)

    commands.add_parser(
        "logout", help="sign this computer out and end its key"
    ).set_defaults(func=cmd_logout)

    commands.add_parser("whoami", help="show the current admin").set_defaults(func=cmd_whoami)

    account = commands.add_parser("account", help="your profile + password").add_subparsers(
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

    tokens = commands.add_parser(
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

    twofa = commands.add_parser(
        "2fa", help="two-factor authentication (status/enable/disable)"
    ).add_subparsers(dest="twofa_cmd", required=True)
    twofa.add_parser("status", help="show whether 2FA is enabled").set_defaults(func=cmd_2fa_status)
    sp = twofa.add_parser("enable", help="enroll an authenticator app and turn 2FA on")
    sp.add_argument("--code", help="verification code (otherwise prompted)")
    sp.set_defaults(func=cmd_2fa_enable)
    sp = twofa.add_parser("disable", help="turn 2FA off (re-verifies your password)")
    sp.add_argument("--password", help="account password (otherwise prompted)")
    sp.set_defaults(func=cmd_2fa_disable)
