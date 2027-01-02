"""What somebody who was given only some projects can open: what has a rule, and only for those projects."""

import json
import os
import re
from dataclasses import asdict
from pathlib import Path

import pytest

from app.api import deps
from app.services.reach import ONLY_GIVEN, RULES
from tests.deploy_fakes import host  # noqa: F401
from tests.mail_fakes import cloudflare, mailcow  # noqa: F401
from tests.plugin_people import PASSWORD, seed_people
from tests.reach_people import BLOG_MAIL, MEMBER, NOWHERE, SHOP_MAIL, give, two_projects
from tests.test_console_projects import shop  # noqa: F401
from tests.test_plugin_guards import API, operations

# Needs no sign-in: visitors, GitHub, running apps, and people on their way in.
PUBLIC = [
    r"GET /(status|edge/ask|auth/ways|auth/invite|auth/sso/\{slug\}/authorize)$",
    r"POST /(ai/chat|webhooks/github/\{hook_id\})$",
    r"POST /auth/(login|signup|forgot|reset|accept-invite|sso/callback)$",
]
_P = r"/console/projects/\{slug\}"
# Closed to them on purpose. A new endpoint is sorted here, or gets a rule in app/services/reach.py.
CLOSED = [
    # The whole account: its lists, what it uses, who is in it, and what belongs to no project.
    r"GET /(dashboard|apps|deploys|previews|databases|domains|mail|dns|jobs|backups|usage|teams|audit)$",
    r"\w+ /(team|teams|sso|dns|domains|repositories|deploy-hooks|previews|backups|jobs|databases)/?",
    r"\w+ /(storage|ai|billing|cloudflare|marketplace)/(?!chat$)",
    r"GET /marketplace$",
    r"\w+ /console/(activity|team|usage|analytics(/report(\.csv)?)?)$",
    r"\w+ /account/(notifications|monitors)(/|$)",
    # An app by its name on the server. What they may see of it is under its project.
    r"\w+ /apps/",
    r"(POST|PATCH|DELETE) /deploys/",
    r"GET /deploys/\{\w+\}(/(env|env/waiting|references|settings|explain))?$",
    # Changing a project, its settings, secrets and what is kept beside it.
    r"POST /console/projects$",
    rf"(POST|PUT|PATCH|DELETE) {_P}",
    rf"GET {_P}/(settings/.+|ai-access|cron-jobs.*|dns|errors/.+|security|storage|uptime|cards/storage)$",
    # Mail of the whole account, and setting a domain up or taking it away.
    r"GET /mail/(aliases|usage|relayhosts|domains/\{domain\}/(dkim|setup))$",
    r"POST /mail/(domains|relayhosts|domains/\{domain\}/records)$",
    r"DELETE /mail/domains/\{domain\}$",
    # Platform admins.
    r"\w+ /(admin|platform|tenants|tenant-admins|tenant-resources|plans|plugins|infra|importers)(/|$)",
    r"GET /audit/export\.csv$",
]
CONSOLE_COPY = Path(__file__).parents[1] / "apps/console/src/sample/reach-rules.json"
CLOSED_OPERATIONS = [o for o in operations() if o not in RULES and not any(re.match(p, o) for p in PUBLIC)]


def ask(client, headers, operation: str, names: dict[str, str], body=None):
    method, _, path = operation.partition(" ")
    path = re.sub(r"{(\w+)}", lambda m: str(names.get(m.group(1), "x")), path)
    return client.request(method, API + path, headers=headers, json=body if method != "GET" else None)


def test_every_endpoint_is_sorted():
    wrong = {}
    for operation in operations():
        hits = [p for p in CLOSED + PUBLIC if re.match(p, operation)]
        if (operation in RULES) == bool(hits):
            wrong[operation] = hits
    assert not wrong, wrong
    assert set(RULES) <= set(operations()), "a rule for an endpoint that isn't there"
    for pattern in CLOSED + PUBLIC:
        assert any(re.match(pattern, o) for o in operations()), pattern


def test_what_has_no_rule_is_closed(client):
    people = seed_people(client)
    give()
    for operation in CLOSED_OPERATIONS:
        answer = ask(client, people.member, operation, {}, {})
        assert (answer.status_code, answer.json()["detail"]) == (403, ONLY_GIVEN), operation


def test_everybody_else_is_not_asked(client):
    people = seed_people(client)
    for operation in [o for o in operations() if o.startswith("GET ") and not o.startswith("GET /edge")]:
        for headers in (people.owner, people.member):
            assert ONLY_GIVEN not in ask(client, headers, operation, {}).text, operation


BODIES = {
    "POST /mail/mailboxes": lambda at: {"local_part": "new", "domain": at.mail, "password": "a-long-password-1"},
    "PATCH /mail/mailboxes/{username}": lambda at: {"name": "Ann"},
    "POST /mail/mailboxes/{username}/app-passwords": lambda at: {"app_name": "phone"},
    "POST /mail/mailboxes/{address}/restore": lambda at: {"backup_id": "none"},
    "POST /mail/aliases": lambda at: {"address": f"new@{at.mail}", "goto": "someone@elsewhere.example"},
    "POST /mail/quarantine/actions": lambda at: {"ids": [at.held], "action": "release"},
    "POST /mail/quarantine/delete": lambda at: {"ids": [at.held]},
}


class At:
    """Everything a request can name of one project."""

    def __init__(self, team, which: str, mail: str) -> None:
        made = getattr(team, which, None)
        self.mail, self.held = mail, team.held.get(mail, 999)
        self.names = {
            "slug": which, "app": made["app"] if made else "nope", "deployment_id": made["deploymentId"] if made else "nope",
            "domain": mail, "username": f"ann@{mail}", "address": f"ann@{mail}", "alias_id": str(team.aliases.get(mail, 999)),
            "app_passwd_id": "7",
        }

    def ask(self, client, headers, operation):
        if operation == "GET /mail/quarantine":
            return client.get(f"{API}/mail/quarantine", headers=headers, params={"domain": self.mail})
        body = BODIES.get(operation)
        return ask(client, headers, operation, self.names, body(self) if body else None)


@pytest.fixture
def team(client, shop, mailcow, cloudflare):  # noqa: F811
    return two_projects(client, shop, mailcow)


ABOUT_A_PROJECT = sorted(o for o, rule in RULES.items() if rule.need not in ("own", "filtered"))


def test_nothing_of_another_project_opens(client, team):
    """And its answer is the same as for what isn't there at all, so that it doesn't say that it is."""
    give(look=["shop"], mail=["shop"])
    blog, nowhere = At(team, "blog", BLOG_MAIL), At(team, "nope", "missing.example")
    unassigned = At(team, "nope", NOWHERE)
    for operation in ABOUT_A_PROJECT:
        said = [at.ask(client, team.people.member, operation) for at in (blog, nowhere, unassigned)]
        assert said[0].status_code == 404, (operation, said[0].text)
        texts = {json.dumps({k: v for k, v in s.json().items() if k != "request_id"}) for s in said}
        assert len(texts) == 1, (operation, texts)
    # Nothing changed at the mail server.
    asked = {name for name, _, _ in team.mailcow.calls if re.match("create|edit|delete|act", name)}
    assert not asked


@pytest.mark.parametrize("operation", ["GET " + p for p in ("/console/projects/{slug}", "/deploys/{deployment_id}/logs/stream")])
def test_a_project_they_have_opens(client, team, operation):
    give(look=["shop"])
    assert At(team, "shop", SHOP_MAIL).ask(client, team.people.member, operation).status_code == 200


def test_what_a_rule_opens_isnt_refused_in_their_project(client, team):
    give(look=["shop"], mail=["shop"])
    mine = At(team, "shop", SHOP_MAIL)
    # Asked last: after them there is no mailbox, or nobody signed in.
    for operation in sorted(RULES, key=lambda o: ("DELETE" in o or "delete" in o, o)):
        if operation in ("POST /auth/logout", "POST /account/password"):
            continue
        answer = mine.ask(client, team.people.member, operation)
        assert ONLY_GIVEN not in answer.text and "Project not found" not in answer.text, operation
        if RULES[operation].need in ("look", "any") and operation != "GET /console/projects/{slug}/volumes":
            assert answer.status_code == 200, (operation, answer.text)


@pytest.mark.parametrize(("given", "closed"), [
    ({"look": ["shop"]}, ["GET /console/projects/{slug}/mail", "GET /mail/domains/{domain}", "POST /mail/aliases"]),
    ({"mail": ["shop"]}, ["GET /console/projects/{slug}/logs", "GET /console/projects/{slug}/variables"]),
])
def test_looking_and_mail_are_two_things(client, team, given, closed):
    give(**given)
    for operation in closed:
        answer = At(team, "shop", SHOP_MAIL).ask(client, team.people.member, operation)
        assert (answer.status_code, answer.json()["detail"]) == (403, ONLY_GIVEN), operation


@pytest.mark.parametrize("name", [f"ANN@{BLOG_MAIL.upper()}", f"ann@{SHOP_MAIL}@{BLOG_MAIL}", f"ann@{BLOG_MAIL}@{SHOP_MAIL}", BLOG_MAIL, "ann"])
def test_a_mailbox_written_another_way_is_no_way_in(client, team, name):
    give(mail=["shop"])
    for method, more in (("PATCH", ""), ("DELETE", ""), ("GET", "/app-passwords"), ("GET", "/backups")):
        answer = client.request(
            method, f"{API}/mail/mailboxes/{name}{more}", headers=team.people.member,
            json={"name": "x"} if method == "PATCH" else None,
        )
        assert answer.status_code == 404, (method, more, answer.text)


@pytest.mark.parametrize("address", [
    f"new@{SHOP_MAIL},other@{BLOG_MAIL}", f"new@{BLOG_MAIL} x@{SHOP_MAIL}", f"new@{SHOP_MAIL}\nother@{BLOG_MAIL}", f"NEW@{BLOG_MAIL.upper()}",
])
def test_an_address_with_another_one_in_it_is_no_way_in(client, team, address):
    give(mail=["shop"])
    answer = client.post(f"{API}/mail/aliases", headers=team.people.member, json={"address": address, "goto": "a@b.example"})
    assert answer.status_code in (403, 404, 422), answer.text
    assert not [c for c in team.mailcow.calls if c[0] == "create_alias"]


def test_held_mail_of_another_project_isnt_released_with_their_own(client, team):
    give(mail=["shop"])
    answer = client.post(
        f"{API}/mail/quarantine/actions", headers=team.people.member,
        json={"ids": [team.held[SHOP_MAIL], team.held[BLOG_MAIL]], "action": "release"},
    )
    assert answer.status_code == 404, answer.text
    assert len(team.mailcow.held) == 3


def test_the_old_pages_graphql_and_signing_in_elsewhere_are_closed(client):
    people = seed_people(client)
    assert client.post("/graphql", headers=people.member, json={"query": "{ __typename }"}).status_code == 200
    page = client.get("/auth/login")
    token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
    signed = client.post(
        "/auth/login", data={"email": MEMBER, "password": PASSWORD, "csrf_token": token}, follow_redirects=False
    )
    assert signed.status_code == 303, signed.text
    assert client.get("/dashboard").status_code == 200
    give()
    assert client.post("/graphql", headers=people.member, json={"query": "{ __typename }"}).status_code == 403
    for path in ("/dashboard", "/mail", "/oidc/authorize?client_id=x&redirect_uri=https://x.example&response_type=code"):
        answer = client.get(path, follow_redirects=False)
        assert answer.status_code in (403, 422), path
        if answer.status_code == 403:
            assert ONLY_GIVEN in answer.text


def test_a_key_and_an_ai_app_have_the_reach_of_their_person(client, team):
    key = client.post(f"{API}/account/tokens", headers=team.people.member, json={"name": "laptop"}).json()
    by_key = {"Authorization": f"Bearer {key['token']}"}
    ai = client.post(f"{API}/console/ai-apps", headers=team.people.member, json={"name": "Claude", "days": 30}).json()
    by_ai = {"Authorization": f"Bearer {ai['secret']}", "Accept": "application/json"}

    def tool(name, **arguments):
        answer = client.post("/mcp", headers=by_ai, json={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments},
        })
        assert answer.status_code == 200, answer.text
        return answer.text

    assert client.get(f"{API}/apps", headers=by_key).status_code == 200
    give(look=["shop"])
    assert client.get(f"{API}/apps", headers=by_key).status_code == 403
    assert client.get(f"{API}/console/projects/shop", headers=by_key).status_code == 200
    assert client.get(f"{API}/console/projects/blog", headers=by_key).status_code == 404
    assert ONLY_GIVEN in tool("list_apps")


def test_taking_a_project_away_works_at_once(client, team):
    give(look=["shop"])
    path = f"{API}/console/projects/shop"
    assert client.get(path, headers=team.people.member).status_code == 200
    give()
    assert client.get(path, headers=team.people.member).status_code == 404


def test_signing_in_is_checked_first(client):
    assert client.get(f"{API}/apps").status_code == 401
    assert deps.AI_APP  # The mark that only the panel itself sets.


def test_the_console_reads_these_rules():
    """Its sample data refuses what the panel refuses, so a button that leads nowhere is found without a server.

    After an intended change: UPDATE_SNAPSHOTS=1 pytest tests/test_reach_rules.py
    """
    current = {operation: asdict(rule) for operation, rule in RULES.items()}
    if os.environ.get("UPDATE_SNAPSHOTS"):
        CONSOLE_COPY.write_text(json.dumps(current, indent=2) + "\n")
    assert json.loads(CONSOLE_COPY.read_text()) == current
