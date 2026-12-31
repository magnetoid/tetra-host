"""`/api/v1/marketplace`: the apps that can be installed, and what one of them is made of."""

from app.modules.apps.marketplace import documentation, megabytes, ports_of, version_of
from tests.plugin_people import seed_people

URL = "/api/v1/marketplace"


def test_the_list_is_small_and_has_no_compose_text(client):
    people = seed_people(client)
    answer = client.get(URL, headers=people.member)
    assert answer.status_code == 200
    assert len(answer.content) < 150_000
    body = answer.json()
    assert len(body["categories"]) == 14 and len(body["apps"]) > 200
    ghost = next(app for app in body["apps"] if app["id"] == "ghost")
    assert set(ghost) == {"id", "name", "description", "category", "tags", "logo", "popular"}


def test_an_app_says_what_it_is_made_of(client):
    people = seed_people(client)
    app = client.get(f"{URL}/wordpress", headers=people.member).json()
    assert app["name"] == "WordPress" and app["source"] == "Coolify, Apache 2.0"
    assert "utm_" not in app["documentation"] and app["documentation"].startswith("https://")
    first, _, alone = app["kinds"]
    assert first["slug"] == "wordpress-with-mariadb" and first["recommended"]
    assert first["parts"] == [
        {"name": "WordPress", "image": "wordpress:latest", "version": ""},
        {"name": "MariaDB", "image": "mariadb:11", "version": "11"},
    ]
    assert first["memory_mb"] == 2 * alone["memory_mb"] > 0
    assert first["ports"] == []


def test_the_ports_that_an_app_opens_are_named(client):
    people = seed_people(client)
    gitea = client.get(f"{URL}/gitea", headers=people.owner).json()
    assert gitea["kinds"][0]["ports"] == [{"server": 22222, "app": 22, "protocol": "tcp"}]
    minecraft = client.get(f"{URL}/minecraft", headers=people.owner).json()
    assert minecraft["kinds"][0]["ports"] == [{"server": None, "app": 25565, "protocol": "tcp"}]


def test_every_app_has_a_page(client):
    people = seed_people(client)
    for app in client.get(URL, headers=people.owner).json()["apps"]:
        answer = client.get(f"{URL}/{app['id']}", headers=people.owner)
        assert answer.status_code == 200, app["id"]
        for kind in answer.json()["kinds"]:
            assert kind["parts"] and kind["memory_mb"] > 0, kind["slug"]
            assert not any("$" in part["name"] + part["version"] for part in kind["parts"]), kind["slug"]


def test_no_link_tells_who_sent_the_person(client):
    people = seed_people(client)
    for app in client.get(URL, headers=people.owner).json()["apps"]:
        link = client.get(f"{URL}/{app['id']}", headers=people.owner).json()["documentation"]
        assert "utm" not in link and "%3F" not in link, app["id"]


def test_the_memory_is_what_the_containers_get(client):
    """A part with a limit of its own keeps it when it's installed."""
    people = seed_people(client)
    alone = client.get(f"{URL}/openwa", headers=people.owner).json()["kinds"]
    assert min(kind["memory_mb"] for kind in alone) == 2048


def test_what_is_not_there_and_what_cannot_be_offered_yet(client):
    people = seed_people(client)
    for app_id in ("nothing", "bugsink", "wordpress-with-mysql"):
        answer = client.get(f"{URL}/{app_id}", headers=people.owner)
        assert answer.status_code == 404
        assert answer.json()["detail"] == "This app isn't in the marketplace."


def test_a_visitor_gets_nothing(client):
    assert client.get(URL).status_code == 401


def test_small_things():
    assert version_of("ghcr.io/owner/app:1.2") == "1.2"
    assert version_of("localhost:5000/app") == ""
    assert version_of("app:${VERSION:-3.4}") == "3.4"
    assert version_of("app:${VERSION}") == version_of("app:latest") == version_of("app@sha256:ab") == ""
    # A name that always means the newest one is no version.
    assert version_of("redis:alpine") == version_of("app:latest-ce") == version_of("app:main") == ""
    assert documentation("https://a.example/docs?utm_source=x&page=2") == "https://a.example/docs?page=2"
    assert documentation("https://a.example/docs?tab=x?utm_source=y") == "https://a.example/docs?tab=x"
    assert documentation("https://a.example/docs#part?utm_source=y") == "https://a.example/docs#part"
    assert documentation("https://a.example/docs?utm_source=y&page=2#part") == "https://a.example/docs?page=2#part"
    assert megabytes("${LIMIT:-2g}") == 2048 and megabytes("512M") == 512 and megabytes(1073741824) == 1024
    assert megabytes("much") == megabytes(None) == megabytes("") == 0
    assert documentation("javascript:alert(1)") == documentation("") == ""
    assert ports_of({"ports": ["${P:-22222}:22", "127.0.0.1:81:80", "9:9/udp", 70, {"target": 5, "published": "6"}]}) == [
        (22222, 22, "tcp"), (81, 80, "tcp"), (9, 9, "udp"), (None, 70, "tcp"), (6, 5, "tcp"),
    ]
