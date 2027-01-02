"""tetra: the command line of Tetra Host. It does what the console does, over the same API."""

import argparse
from typing import Any

import httpx

from tetra_cli import __version__
from tetra_cli.client import TetraError
from tetra_cli.commands import (
    account,
    accounts,
    addons,
    ai_apps,
    apps,
    backups,
    databases,
    deploys,
    domains,
    imports,
    mail,
    monitoring,
    platform,
    projects,
    security,
    team,
)
from tetra_cli.output import die

# In the order in which `tetra --help` lists them.
AREAS = (
    account, projects, apps, deploys, databases, backups, domains, mail, monitoring, security, addons, team, ai_apps,
    accounts, platform, imports,
)
_RAN_OUT = {"Invalid session token.", "Admin session is no longer valid."}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tetra", description="Tetra Host CLI — dashboard parity for the terminal.")
    p.add_argument("--version", action="version", version=f"tetra-cli {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    for area in AREAS:
        area.add_to(sub)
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
