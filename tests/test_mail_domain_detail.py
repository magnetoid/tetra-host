"""One domain's mail in one answer: mailboxes, aliases, what DNS needs and what it has, the
plan's use, and how to connect a mail app."""

import asyncio

import pytest

from app.config import get_settings
from app.modules.domains import dns_lookup
from tests.mail_fakes import cloudflare, mailcow  # noqa: F401 (fixtures)
from tests.plugin_people import seed_people
from tests.test_mail_roles import _events, _own

URL = "/api/v1/mail/domains/acme.example"
HOST = "mail.platform.example"
DKIM = "v=DKIM1;k=rsa;p=KEY-acme.example"


@pytest.fixture
def mail_settings(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "mail_hostname", HOST, raising=False)
    monkeypatch.setattr(settings, "mail_webmail_url", "https://webmail.platform.example", raising=False)
    return settings


@pytest.fixture
def public_dns(monkeypatch):
    """Public DNS as a dict of (kind, name) -> answers; a None value means DNS doesn't answer."""
    answers: dict[tuple[str, str], list[str] | None] = {}

    async def look_up(kind: str, name: str) -> list[str]:
        found = answers.get((kind, name), [])
        if found is None:
            raise dns_lookup.DnsSilent
        return found

    monkeypatch.setattr(dns_lookup, "look_up", look_up)
    return answers


def _acme(client, mailcow):  # noqa: F811
    people = seed_people(client)
    mailcow.add_domain("acme.example")
    mailcow.add_mailbox("ann@acme.example", quota_mb=1024, used_mb=512)
    asyncio.run(_own("acme", domains=("acme.example",)))
    return people


def test_detail_of_own_domain(client, mailcow, cloudflare, mail_settings, public_dns):  # noqa: F811
    people = _acme(client, mailcow)
    client.post("/api/v1/mail/aliases", headers=people.owner, json={"address": "hi@acme.example", "goto": "ann@acme.example"})
    detail = client.get(URL, headers=people.member)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert (body["domain"], body["active"]) == ("acme.example", True)
    assert [(m["username"], m["percent_used"]) for m in body["mailboxes"]] == [("ann@acme.example", 50)]
    assert [a["address"] for a in body["aliases"]] == ["hi@acme.example"]
    assert [r["type"] for r in body["records"]] == ["MX", "TXT", "TXT", "TXT"]
    assert body["usage"]["mailboxes_used"] == 1
    assert body["webmail_url"] == "https://webmail.platform.example"
    assert body["client_settings"] == {"imap_host": HOST, "imap_port": 993, "smtp_host": HOST, "smtp_ports": [465, 587]}


def test_client_settings_are_empty_without_a_mail_host(client, mailcow, cloudflare, public_dns):  # noqa: F811
    people = _acme(client, mailcow)
    assert client.get(URL, headers=people.member).json()["client_settings"] is None


def test_other_teams_domain_is_404(client, mailcow, cloudflare, mail_settings, public_dns):  # noqa: F811
    people = seed_people(client)
    mailcow.add_domain("other.example")
    asyncio.run(_own("other", domains=("other.example",)))
    for answer in (
        client.get("/api/v1/mail/domains/other.example", headers=people.owner),
        client.post("/api/v1/mail/domains/other.example/records", headers=people.owner),
    ):
        assert (answer.status_code, answer.json()["detail"]) == (404, "Mail domain not found.")


def test_records_compared(client, mailcow, cloudflare, mail_settings, public_dns):  # noqa: F811
    people = _acme(client, mailcow)
    public_dns[("MX", "acme.example")] = [f"10 {HOST}."]
    public_dns[("TXT", "acme.example")] = ["google-site-verification=x", "v=spf1 include:elsewhere.example -all"]
    public_dns[("TXT", "_dmarc.acme.example")] = None  # DNS doesn't answer
    records = {r["name"]: r for r in client.get(URL, headers=people.member).json()["records"] if r["type"] == "TXT"}
    mx = next(r for r in client.get(URL, headers=people.member).json()["records"] if r["type"] == "MX")
    assert (mx["state"], mx["found"]) == ("ok", [HOST])
    assert records["acme.example"]["state"] == "different"
    assert records["acme.example"]["found"] == ["v=spf1 include:elsewhere.example -all"]
    assert (records["dkim._domainkey.acme.example"]["state"], records["dkim._domainkey.acme.example"]["wanted"]) == ("missing", DKIM)
    assert (records["_dmarc.acme.example"]["state"], records["_dmarc.acme.example"]["unknown"]) == ("missing", True)


def test_records_are_read_from_the_teams_zone(client, mailcow, cloudflare, mail_settings, public_dns):  # noqa: F811
    people = _acme(client, mailcow)
    cloudflare.add_zone("z1", "acme.example")
    asyncio.run(_own("acme", zone="z1"))
    cloudflare.add_record("z1", "MX", "acme.example", HOST, priority=10)
    public_dns[("MX", "acme.example")] = []  # what public DNS says doesn't count here
    mx = next(r for r in client.get(URL, headers=people.member).json()["records"] if r["type"] == "MX")
    assert mx["state"] == "ok"


def test_add_missing_records_only_in_own_zone(client, mailcow, cloudflare, mail_settings, public_dns):  # noqa: F811
    people = _acme(client, mailcow)
    answer = client.post(f"{URL}/records", headers=people.owner)
    assert (answer.status_code, answer.json()["detail"]) == (
        409, "This domain's DNS isn't kept here. Add these records where it is.",
    )
    assert client.post(f"{URL}/records", headers=people.member).status_code == 403

    cloudflare.add_zone("z1", "acme.example")
    asyncio.run(_own("acme", zone="z1"))
    cloudflare.add_record("z1", "TXT", "acme.example", "v=spf1 include:elsewhere.example -all")
    answer = client.post(f"{URL}/records", headers=people.owner)
    assert answer.status_code == 200, answer.text
    report = {(r["record_type"], r["name"]): r["status"] for r in answer.json()["dns_records"]}
    assert report == {
        ("MX", "acme.example"): "created",
        ("TXT", "acme.example"): "skipped",  # a different SPF is kept: two would break both
        ("TXT", "dkim._domainkey.acme.example"): "created",
        ("TXT", "_dmarc.acme.example"): "created",
    }
    assert len([r for r in cloudflare.records["z1"] if r.content.startswith("v=spf1")]) == 1
    assert ("mail.records", "acme.example", "3 added") in _events()
    states = {r["name"] + r["type"]: r["state"] for r in client.get(URL, headers=people.member).json()["records"]}
    assert states == {
        "acme.exampleMX": "ok", "acme.exampleTXT": "different",
        "dkim._domainkey.acme.exampleTXT": "ok", "_dmarc.acme.exampleTXT": "ok",
    }


def test_mailcow_silent_is_503_with_a_sentence(client, mailcow, cloudflare, mail_settings, public_dns):  # noqa: F811
    from tests.test_mail_domains import _give

    people = _acme(client, mailcow)
    asyncio.run(_give("acme", address="acme.example"))  # so the setup check gets as far as Mailcow
    mailcow.silent = True
    for path in (URL, "/api/v1/mail/usage", "/api/v1/mail/domains/acme.example/setup"):
        answer = client.get(path, headers=people.member)
        assert (answer.status_code, answer.json()["detail"]) == (503, "Mail can't be reached right now."), (path, answer.status_code, answer.text)


def test_held_messages_for_one_domain(client, mailcow, cloudflare):  # noqa: F811
    people = seed_people(client)
    for name in ("acme.example", "shop.example"):
        mailcow.add_domain(name)
    asyncio.run(_own("acme", domains=("acme.example", "shop.example")))
    mailcow.hold("ann@acme.example", "One")
    mailcow.hold("bob@shop.example", "Two")
    held = client.get("/api/v1/mail/quarantine?domain=acme.example", headers=people.member).json()
    assert [h["subject"] for h in held] == ["One"]
    assert len(client.get("/api/v1/mail/quarantine", headers=people.member).json()) == 2


def test_nothing_is_added_when_the_zone_cant_be_read(client, mailcow, cloudflare, mail_settings, public_dns):  # noqa: F811
    """Public DNS can't say what the zone has: adding on its word could make a second SPF."""
    people = _acme(client, mailcow)
    cloudflare.add_zone("z1", "acme.example")
    asyncio.run(_own("acme", zone="z1"))
    cloudflare.records_unreadable = True
    answer = client.post(f"{URL}/records", headers=people.owner)
    assert (answer.status_code, answer.json()["detail"]) == (
        409, "The DNS records of this domain couldn't be read, so nothing was added. Try again in a few minutes.",
    )
    assert cloudflare.records["z1"] == []


def test_a_second_record_of_the_same_kind_is_not_ok():
    """Two SPF records break both (RFC 7208, 4.5), even when one of them is the right one."""
    from app.modules.mail.records import compare

    spf = "v=spf1 mx -all"
    assert compare("TXT", "acme.example", spf, [spf, "v=spf1 include:old.example -all"])["state"] == "different"
    assert compare("TXT", "acme.example", spf, [spf, "google-site-verification=abc"])["state"] == "ok"
    assert compare("MX", "acme.example", "mail.example", ["10 mail.example.", "20 backup.example."])["state"] == "ok"
