"""`tetra team reach` and what `tetra team invite` and `list` say of it."""

import json

import httpx
import pytest

from tests.test_cli import make_client
from tetra_cli import panel
from tetra_cli.__main__ import main

ANN = {"id": "ann-1", "email": "ann@acme.example", "role": "member", "is_active": True}


@pytest.fixture
def asked(monkeypatch):
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        if request.method != "GET":
            seen.append((request.method, request.url.path.removeprefix("/api/v1"), body))
        if request.url.path.endswith("/reach"):
            member = ANN | {"reach": body}
            return httpx.Response(200, json={"member": member, "pushes_off": ["shop"], "pushes_unknown": []})
        if request.url.path.endswith("/invites"):
            return httpx.Response(200, json={"token": "t", "accept_url": "/auth/accept-invite?token=t"})
        given = {"everything": False, "projects": [{"project": "shop", "look": True, "mail": False}]}
        return httpx.Response(200, json={"members": [ANN | {"reach": given}], "invites": []})

    monkeypatch.setattr(panel, "client", lambda *a, **k: make_client(answer))
    return seen


def test_projects_are_given_by_name(asked, capsys):
    assert main(["team", "reach", "Ann@acme.example", "--look", "shop", "--mail", "shop", "--look", "blog"]) == 0
    assert asked == [("PUT", "/team/members/ann-1/reach", {"everything": False, "projects": [
        {"project": "shop", "look": True, "mail": True}, {"project": "blog", "look": True, "mail": False},
    ]})]
    said = capsys.readouterr().out
    assert "only shop (look, mail), blog (look)" in said
    assert "no longer deploys shop" in said


def test_everything_and_nothing(asked, capsys):
    assert main(["team", "reach", "ann@acme.example", "--everything", "--all-mail"]) == 0
    assert main(["team", "reach", "ann@acme.example", "--nothing"]) == 0
    assert [body for _, _, body in asked] == [
        {"everything": True, "looks_after_mail": True}, {"everything": False, "projects": []},
    ]
    assert main(["team", "reach", "ann@acme.example", "--everything", "--look", "shop"]) != 0
    assert main(["team", "reach", "ann@acme.example", "--all-mail"]) != 0
    assert len(asked) == 2


def test_without_options_it_only_tells(asked, capsys):
    assert main(["team", "reach", "ann@acme.example"]) == 0
    assert main(["team", "list"]) == 0
    assert capsys.readouterr().out.count("only shop (look)") == 2
    assert asked == []


def test_an_invitation_can_carry_it(asked):
    assert main(["team", "invite", "new@acme.example", "--mail", "shop"]) == 0
    assert asked[0][2] == {"email": "new@acme.example", "role": "member", "reach": {
        "everything": False, "projects": [{"project": "shop", "look": False, "mail": True}],
    }}
