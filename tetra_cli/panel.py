"""What the commands ask the panel in the same way."""

import argparse
import re
import time
from collections.abc import Callable

import httpx

from tetra_cli.client import TetraClient, TetraError
from tetra_cli.config import load_config
from tetra_cli.output import c

# An id is a UUID. Lists show its first 8 characters.
_START_OF_ID = re.compile(r"[0-9a-f][0-9a-f-]{5,34}")


def only_id(rows: list[dict], start: str, what: str) -> str:
    """The id of the one row that begins with ``start``."""
    found = [row["id"] for row in rows if row["id"].startswith(start)]
    if len(found) == 1:
        return found[0]
    if found:
        raise TetraError(f"more than one {what} starts with {start}. Type more of the id.")
    raise TetraError(f"no {what} {start}")


def whole_id(wanted: str, what: str, rows: Callable[[], list[dict]]) -> str:
    """The panel takes only whole ids. ``rows`` is asked only for the start of one."""
    return only_id(rows(), wanted, what) if _START_OF_ID.fullmatch(wanted) else wanted


def client(require_auth: bool = True) -> TetraClient:
    cfg = load_config()
    if require_auth and not cfg["token"]:
        raise TetraError("not logged in — run `tetra login` first")
    return TetraClient(cfg["url"], cfg["token"])


def in_project(rows: list, project: str) -> list:
    """With ``--project``, the rows of that project, or with ``-`` those of none."""
    if not project:
        return rows
    wanted = "" if project == "-" else project
    return [row for row in rows if (row.get("project") or "") == wanted]


def project_note(row: dict) -> str:
    return f"  {c('project ' + row['project'], '90')}" if row.get("project") else ""


def default_team(client: TetraClient, team: str | None) -> str:
    if team:
        return team
    teams = client.teams()
    if len(teams) != 1:
        raise TetraError("You can see several teams; pass --team <slug>.")
    return teams[0]["slug"]


def placement(client: TetraClient, args: argparse.Namespace) -> str | None:
    """The environment id for ``--project P [--env E]`` (E defaults to production)."""
    project = getattr(args, "project", None)
    env = getattr(args, "env", None)
    if not project:
        if env:
            raise TetraError("--env needs --project.")
        return None
    team = default_team(client, getattr(args, "team", None))
    wanted = env or "production"
    for e in client.environments(team, project):
        if wanted in (e["slug"], e["id"]):
            return e["id"]
    raise TetraError(f"Project {project} has no environment '{wanted}'.")


def find_environment(client: TetraClient, where: str, team: str | None) -> str:
    """The id of ``project/environment``, or of ``project`` alone (its production)."""
    project, _, env = where.partition("/")
    wanted = env or "production"
    for e in client.environments(default_team(client, team), project):
        if wanted in (e["slug"], e["id"]):
            return e["id"]
    raise TetraError(f"Project {project} has no environment '{wanted}'.")


def add_placement_args(sp: argparse.ArgumentParser) -> None:
    sp.add_argument("--project", help="create it in this project (slug)")
    sp.add_argument("--env", help="environment slug in --project (default: production)")
    sp.add_argument("--team", help="team slug, when you can see several")


PROJECT_FILTER_HELP = "only those of this project, by its address; - for those of no project"


def follow_deployment(client: TetraClient, deployment_id: str) -> dict:
    """Prints the log of a deployment until the deployment is over, and returns how it ended. A log can end
    before that: the panel stops one after 15 minutes. The next starts over, from its first line."""
    printed = 0
    while True:
        line = 0
        try:
            for event, data in client.stream_deploy_logs(deployment_id):
                if event == "log":
                    line += 1
                    if line > printed:
                        print(data)
                        printed = line
                elif event == "error":
                    raise TetraError(data.get("message") or "log stream failed")
        except httpx.TransportError:
            pass  # Whether the panel is still there shows below.
        status = client.deploy_status(deployment_id)
        if status["status"] not in {"queued", "building"}:
            return status
        time.sleep(2)
