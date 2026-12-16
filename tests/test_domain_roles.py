"""Owners and admins change domains and DNS. Members look at all of it."""

import re

import pytest

from tests.plugin_people import PASSWORD, seed_people

ZONE = "/api/v1/dns/zones/z1"
RECORD = {"type": "A", "name": "shop", "content": "192.0.2.1"}
WRITES = [
    ("POST", "/api/v1/domains", {"project": "blog", "hostname": "www.acme.example"}),
    ("POST", "/api/v1/domains/d1/verify", None),
    ("DELETE", "/api/v1/domains/d1", None),
    ("POST", "/api/v1/console/projects/shop/domains", {"app": "shop", "hostname": "a.example"}),
    ("POST", f"{ZONE}/records", RECORD),
    ("PUT", f"{ZONE}/records/r1", RECORD),
    ("DELETE", f"{ZONE}/records/r1", None),
    ("POST", f"{ZONE}/import", {"bind": "shop 1 IN A 192.0.2.1"}),
    ("PATCH", f"{ZONE}/settings", {"setting": "ssl", "value": "full"}),
    ("PATCH", f"{ZONE}/dnssec", {"status": "active"}),
    ("POST", f"{ZONE}/purge", {"everything": True}),
]
REFUSAL = "Only owners and admins can change this."


@pytest.mark.parametrize(("method", "address", "body"), WRITES)
def test_members_cannot_change_anything(client, method, address, body):
    people = seed_people(client)
    answer = client.request(method, address, headers=people.member, json=body)
    assert (answer.status_code, answer.json()["detail"]) == (403, REFUSAL)
    # The others get past that check, and are then told that the thing isn't theirs or isn't there.
    for headers in (people.owner, people.admin, people.platform):
        answer = client.request(method, address, headers=headers, json=body)
        assert answer.json().get("detail") != REFUSAL


@pytest.mark.parametrize("address", ["/api/v1/domains", "/api/v1/domains/overview", "/api/v1/dns"])
def test_members_can_look(client, address):
    people = seed_people(client)
    assert client.get(address, headers=people.member).status_code == 200


def test_no_write_was_forgotten(client):
    """A new way to change a domain or a record needs the same check."""
    writes = {
        (method.upper(), re.sub(r"{[^}]+}", "x", path))
        for path, methods in client.app.openapi()["paths"].items()
        for method in methods
        if method != "get" and re.match(r"/api/v1/(domains|dns)(/|$)|.*/console/projects/[^/]+/domains$", path)
    }
    tested = {(m, re.sub(r"/(d1|z1|r1|shop)(?=/|$)", "/x", a)) for m, a, _ in WRITES}
    assert writes == tested


def test_the_old_dns_pages_refuse_members_too(client):
    seed_people(client)
    page = client.get("/auth/login").text
    token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    client.post(
        "/auth/login",
        data={"email": "member@acme.example", "password": PASSWORD, "csrf_token": token},
    )
    assert client.get("/dns").status_code == 200
    form = {
        "zone_id": "z1", "record_type": "A", "name": "shop", "content": "192.0.2.1",
        "csrf_token": token,
    }
    for address in ("/dns/records/create", "/dns/records/r1/edit", "/dns/records/r1/delete"):
        assert client.post(address, data=form).status_code == 403
