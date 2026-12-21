"""`/api/v1/console/team`: the team's name, which owners and admins change."""

from tests.plugin_people import seed_people

TEAM = "/api/v1/console/team"


def test_the_team_is_renamed_by_its_owners_and_admins(client):
    people = seed_people(client)
    assert client.get(TEAM, headers=people.member).json() == {"name": "Acme", "slug": "acme"}
    renamed = client.patch(TEAM, headers=people.admin, json={"name": "  Acme   Studio "})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json() == {"name": "Acme Studio", "slug": "acme"}
    assert client.get(TEAM, headers=people.other).json()["name"] == "Other"
    events = client.get("/api/v1/console/activity", headers=people.owner).json()["events"]
    assert (events[0]["action"], events[0]["details"]) == ("team.rename", "Acme → Acme Studio")


def test_members_cannot_and_a_name_is_needed(client):
    people = seed_people(client)
    refused = client.patch(TEAM, headers=people.member, json={"name": "Mine"})
    assert refused.status_code == 403
    empty = client.patch(TEAM, headers=people.owner, json={"name": "   "})
    assert (empty.status_code, empty.json()["detail"]) == (422, "Enter a name of at most 120 characters.")


def test_changes_to_the_team_show_in_its_activity(client):
    people = seed_people(client)
    made = client.post("/api/v1/team/invites", headers=people.owner, json={"email": "new@acme.example", "role": "admin"})
    assert made.status_code == 200, made.text
    client.delete(f"/api/v1/team/invites/{made.json()['invite']['id']}", headers=people.owner)
    members = {m["email"]: m["id"] for m in client.get("/api/v1/team", headers=people.owner).json()["members"]}
    client.post(f"/api/v1/team/members/{members['member@acme.example']}/role", headers=people.owner, json={"role": "admin"})
    client.delete(f"/api/v1/team/members/{members['admin@acme.example']}", headers=people.owner)
    events = client.get("/api/v1/console/activity", headers=people.owner).json()["events"]
    seen = [(e["action"], e["target"], e["details"]) for e in events if e["action"].startswith("team.")]
    assert seen == [
        ("team.remove", "admin@acme.example", ""),
        ("team.role", "member@acme.example", "admin"),
        ("team.invite_cancel", "new@acme.example", ""),
        ("team.invite", "new@acme.example", "admin"),
    ]
    assert not [e for e in client.get("/api/v1/console/activity", headers=people.other).json()["events"]
                if e["action"].startswith("team.")]
