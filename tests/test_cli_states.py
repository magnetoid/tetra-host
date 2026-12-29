"""What `tetra project` says about how each service is."""

import httpx
import pytest

from tests.test_cli import make_client
from tetra_cli.cli import main
from tetra_cli.service_words import how_it_is, problem_lines

FAILED = {
    "what": "Build failed", "at": "2026-12-29T14:05:09Z", "deployment": "d1", "still": "2026-12-20T09:00:00Z",
}
CRASH = {"what": "Keeps crashing", "at": None, "deployment": "", "still": None}
APP = {
    "id": "s1", "kind": "app", "name": "website", "ref": "website", "detail": "App from Git", "address": None,
    "state": "running", "everRan": True, "deploying": False, "crashing": False, "busy": None, "problems": [],
    "liveSince": "2026-12-20T09:00:00Z",
}
DATABASE = {**APP, "id": "s2", "ref": "s2", "kind": "database", "name": "main-db", "detail": "Postgres 17", "liveSince": None}
PREVIEW = {**APP, "origin": "git", "state": "stopped", "liveSince": None}


@pytest.mark.parametrize(("service", "word", "lines"), [
    (APP, "live", []),
    (DATABASE, "running", []),
    ({**APP, "state": "stopped"}, "stopped", []),
    ({**DATABASE, "state": "stopped"}, "stopped", []),
    ({**APP, "state": "unknown"}, "can't be checked now", []),
    ({**APP, "state": "stopped", "everRan": False, "liveSince": None}, "not live yet", []),
    # One from a template, from before the panel kept when it went live.
    ({**APP, "state": "stopped", "liveSince": None}, "stopped", []),
    # A preview counts as an app that ran, also when none of its builds went well.
    ({**PREVIEW, "problems": [{**FAILED, "still": None}]}, "not live yet", ["Build failed 29 Dec, 14:05"]),
    (PREVIEW, "not live yet", []),
    ({**PREVIEW, "state": "unknown"}, "not live yet", []),
    ({**PREVIEW, "state": "running"}, "live", []),
    ({**PREVIEW, "busy": "deploying"}, "deploying now", []),
    ({**PREVIEW, "liveSince": APP["liveSince"]}, "stopped", []),
    ({**APP, "busy": "deploying"}, "deploying now", []),
    ({**APP, "busy": "restoring"}, "being restored", []),
    ({**DATABASE, "busy": "starting", "state": "unknown"}, "starting", []),
    ({**APP, "problems": [FAILED]}, "live", ["Build failed 29 Dec, 14:05. The version from 20 Dec still runs"]),
    ({**APP, "problems": [{**FAILED, "still": "2026-12-29T09:00:00Z"}]}, "live",
     ["Build failed 29 Dec, 14:05. The version from 29 Dec, 09:00 still runs"]),
    ({**APP, "state": "stopped", "problems": [{**FAILED, "still": None}]}, "stopped", ["Build failed 29 Dec, 14:05"]),
    ({**APP, "state": "stopped", "everRan": False, "problems": [{**FAILED, "still": None}]}, "not live yet",
     ["Build failed 29 Dec, 14:05"]),
    ({**DATABASE, "state": "stopped", "crashing": True, "problems": [CRASH]}, "keeps crashing", []),
    ({**APP, "state": "stopped", "crashing": True, "problems": [CRASH, {**FAILED, "still": None}]}, "keeps crashing",
     ["Build failed 29 Dec, 14:05"]),
    ({**APP, "state": "stopped", "problems": [{**CRASH, "what": "Stands still since its backup"}]},
     "stands still since its backup", []),
    ({**APP, "problems": [{**CRASH, "what": "mailer stopped with an error"}]}, "live", ["mailer stopped with an error"]),
])
def test_how_a_service_is(service, word, lines):
    assert (how_it_is(service), problem_lines(service)) == (word, lines)


@pytest.mark.parametrize(("old", "word"), [
    ({"deploying": True}, "deploying now"), ({"crashing": True, "state": "stopped"}, "keeps crashing"),
    ({"everRan": False, "state": "stopped", "liveSince": None}, "not live yet"), ({}, "live"),
])
def test_a_panel_from_before(old, word):
    """One that is older than this computer's ``tetra`` doesn't send the newer fields."""
    service = {k: v for k, v in APP.items() if k not in ("busy", "problems")} | old
    assert (how_it_is(service), problem_lines(service)) == (word, [])


def test_a_panel_that_doesnt_say_since_when_it_is_live():
    service = {k: v for k, v in PREVIEW.items() if k != "liveSince"}
    assert how_it_is(service) == "stopped"


@pytest.fixture
def panel(monkeypatch):
    services = [
        {**APP, "address": "shop.example", "problems": [FAILED]},
        {**DATABASE, "state": "stopped", "crashing": True, "problems": [CRASH]},
    ]
    answers = {
        "": {"name": "Shop", "environment": {"kind": "staging", "name": "Staging"}, "services": services},
        "/map": {
            "problems": [{"service": "s1", "what": "Build failed", "deployment": "d1"}],
            "data": [], "dataNote": "", "arrows": [], "places": [],
        },
        "/api/v1/databases/s2": {
            "id": "s2", "name": "main-db", "engine_label": "PostgreSQL", "version": "17", "status": "error",
            "host": "main-db", "port": 5432, "backup_cron": "", "backup_keep": 7,
        },
        "/apps/website": {"service": services[0], "live": None, "partsNote": "", "parts": [
            {"name": "mailer", "image": "mail:1", "state": "failed"}, {"name": "queue", "image": "q:1", "state": "crashing"},
        ]},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=answers[request.url.path.removeprefix("/api/v1/console/projects/shop")])

    monkeypatch.setattr("tetra_cli.panel.client", lambda require_auth=True: make_client(handler))


SAYS = "Build failed 29 Dec, 14:05. The version from 20 Dec still runs"


def test_show(panel, capsys):
    assert main(["project", "show", "shop", "--env", "staging"]) == 0
    out = capsys.readouterr().out
    assert f"  website  live  App from Git, shop.example\n    {SAYS}\n" in out
    assert "  main-db  keeps crashing  Postgres 17\n" in out


def test_map_says_a_failure_once(panel, capsys):
    assert main(["project", "map", "shop", "--env", "staging"]) == 0
    assert capsys.readouterr().out == (
        f"website  app, live\n    problem: {SAYS}\nmain-db  Postgres 17, keeps crashing\n"
    )


def test_one_service(panel, capsys):
    assert main(["project", "service", "shop", "website", "--env", "staging"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("website  live\n") and SAYS in out
    assert "mailer  stopped with an error  mail:1" in out and "queue  keeps crashing  q:1" in out
    assert main(["project", "service", "shop", "main-db", "--env", "staging"]) == 0
    assert "Keeps crashing" in capsys.readouterr().out
