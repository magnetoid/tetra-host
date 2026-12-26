"""Account self-service — /api/v1/account (profile + change-password)."""

import base64
import re

import pytest

PASSWORD = "supersecurepassword"
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 40


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def _token(client, email="admin@example.com", password="supersecurepassword") -> str:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _auth(client, **kw) -> dict[str, str]:
    return {"Authorization": f"Bearer {_token(client, **kw)}"}


def test_account_update_profile(client):
    headers = _auth(client)
    r = client.patch(
        "/api/v1/account", headers=headers,
        json={"full_name": "Renamed Admin", "email": "renamed@example.com", "current_password": PASSWORD},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["full_name"] == "Renamed Admin"
    assert body["email"] == "renamed@example.com"
    # persisted — /auth/me reflects it
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.json()["email"] == "renamed@example.com"


@pytest.mark.parametrize("typed", [{}, {"current_password": ""}, {"current_password": "wrong"}])
def test_a_new_email_needs_the_password(client, typed):
    """You sign in with it, so an open session alone must not be enough to take the account over."""
    headers = _auth(client)
    r = client.patch(
        "/api/v1/account", headers=headers, json={"full_name": "New Name", "email": "thief@example.com", **typed}
    )
    assert r.status_code == 400 and "password" in r.json()["detail"]
    me = client.get("/api/v1/auth/me", headers=headers).json()
    assert me["email"] == "admin@example.com" and me["full_name"] != "New Name"


def test_a_new_name_needs_no_password(client):
    r = client.patch(
        "/api/v1/account", headers=_auth(client), json={"full_name": "New Name", "email": "Admin@Example.com "}
    )
    assert r.status_code == 200 and r.json()["full_name"] == "New Name"


def test_the_page_knows_the_last_sign_in(client):
    assert client.get("/api/v1/auth/me", headers=_auth(client)).json()["last_login_at"]


def _photo(data: bytes, kind: str = "png") -> dict[str, str]:
    return {"photo": f"data:image/{kind};base64,{base64.b64encode(data).decode()}"}


def test_a_photo_shows_where_the_person_does_and_can_go(client):
    headers = _auth(client)
    assert client.get("/api/v1/auth/me", headers=headers).json()["photo"] == ""
    kept = client.put("/api/v1/account/photo", headers=headers, json=_photo(PNG))
    assert kept.status_code == 200, kept.text
    photo = _photo(PNG)["photo"]
    assert kept.json()["photo"] == photo
    assert client.get("/api/v1/auth/me", headers=headers).json()["photo"] == photo
    assert client.get("/api/v1/meta/capabilities", headers=headers).json()["person"]["photo"] == photo
    assert [m["photo"] for m in client.get("/api/v1/team", headers=headers).json()["members"]] == [photo]
    gone = client.put("/api/v1/account/photo", headers=headers, json={"photo": ""})
    assert gone.status_code == 200 and gone.json()["photo"] == ""


@pytest.mark.parametrize("body", [
    {"photo": "https://evil.example/track.png"},
    {"photo": "data:image/svg+xml;base64,PHN2Zy8+"},
    {"photo": "data:text/html;base64,PGI+"},
    {"photo": "data:image/png;base64,not base64"},
    _photo(b"<script>alert(1)</script>"),
    _photo(PNG, "jpeg"),
    _photo(PNG + b"\0" * 60_000),
])
def test_only_a_small_real_picture_is_kept(client, body):
    headers = _auth(client)
    assert client.put("/api/v1/account/photo", headers=headers, json=body).status_code == 422
    assert client.get("/api/v1/auth/me", headers=headers).json()["photo"] == ""


def test_account_update_rejects_blank_name(client):
    r = client.patch(
        "/api/v1/account", headers=_auth(client),
        json={"full_name": "   ", "email": "admin@example.com"},
    )
    assert r.status_code == 400
    assert "Name" in r.json()["detail"]


def test_account_change_password_flow(client):
    headers = _auth(client)
    # wrong current → 400
    assert client.post(
        "/api/v1/account/password", headers=headers,
        json={"current_password": "wrong", "new_password": "brandnewsecret1"},
    ).status_code == 400
    # weak new → 400
    assert client.post(
        "/api/v1/account/password", headers=headers,
        json={"current_password": "supersecurepassword", "new_password": "short"},
    ).status_code == 400
    # same as current → 400
    assert client.post(
        "/api/v1/account/password", headers=headers,
        json={"current_password": "supersecurepassword", "new_password": "supersecurepassword"},
    ).status_code == 400
    # valid rotation → 200, and the new password logs in while the old one does not
    ok = client.post(
        "/api/v1/account/password", headers=headers,
        json={"current_password": "supersecurepassword", "new_password": "brandnewsecret1"},
    )
    assert ok.status_code == 200 and ok.json()["ok"] is True
    assert client.post(
        "/api/v1/auth/login", json={"email": "admin@example.com", "password": "supersecurepassword"},
    ).status_code == 401
    assert client.post(
        "/api/v1/auth/login", json={"email": "admin@example.com", "password": "brandnewsecret1"},
    ).status_code == 200


def test_account_requires_auth(client):
    assert client.patch("/api/v1/account", json={"full_name": "x", "email": "x@y.z"}).status_code == 401
    assert client.post(
        "/api/v1/account/password", json={"current_password": "a", "new_password": "b"},
    ).status_code == 401


# ── Panel (session-cookie) surface ──────────────────────────────────────────
def test_panel_account_renders_forms(authenticated_client):
    html = authenticated_client.get("/account").text
    assert 'action="/account/profile"' in html
    assert 'action="/account/password"' in html


def test_panel_account_profile_update(authenticated_client):
    csrf = _extract_csrf(authenticated_client.get("/account").text)
    r = authenticated_client.post(
        "/account/profile",
        data={"full_name": "Panel Renamed", "email": "panel@example.com", "current_password": PASSWORD,
              "csrf_token": csrf},
        follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == "/account?profile=updated"
    assert "panel@example.com" in authenticated_client.get("/account").text


def test_panel_new_email_needs_the_password(authenticated_client):
    html = authenticated_client.get("/account").text
    r = authenticated_client.post(
        "/account/profile",
        data={"full_name": "Panel Renamed", "email": "thief@example.com", "csrf_token": _extract_csrf(html)},
        follow_redirects=False,
    )
    assert r.status_code == 303 and "profile_error" in r.headers["location"]
    assert "thief@example.com" not in authenticated_client.get("/account").text


def test_panel_account_password_change_and_mismatch(authenticated_client):
    csrf = _extract_csrf(authenticated_client.get("/account").text)
    # mismatch → redirected back with an error, password unchanged
    mism = authenticated_client.post(
        "/account/password",
        data={"current_password": "supersecurepassword", "new_password": "brandnewsecret1",
              "confirm_password": "different1234", "csrf_token": csrf},
        follow_redirects=False,
    )
    assert mism.status_code == 303 and "password_error" in mism.headers["location"]
    # valid change → success redirect
    ok = authenticated_client.post(
        "/account/password",
        data={"current_password": "supersecurepassword", "new_password": "brandnewsecret1",
              "confirm_password": "brandnewsecret1", "csrf_token": csrf},
        follow_redirects=False,
    )
    assert ok.status_code == 303 and ok.headers["location"] == "/account?password=changed"


def test_panel_account_profile_rejects_missing_csrf(authenticated_client):
    r = authenticated_client.post(
        "/account/profile",
        data={"full_name": "No CSRF", "email": "nocsrf@example.com", "csrf_token": "bogus"},
        follow_redirects=False,
    )
    assert r.status_code in (400, 403)


# ── A new password ends the other sign-ins ──────────────────────────────────
NEW_PASSWORD = "brandnewsecret1"


def _change_password(client, headers) -> dict:
    answer = client.post(
        "/api/v1/account/password", headers=headers,
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert answer.status_code == 200, answer.text
    return answer.json()


def _is_signed_in(client, headers) -> bool:
    asked = client.post("/graphql", headers=headers, json={"query": "{ dashboard { providers { name } } }"})
    me = client.get("/api/v1/auth/me", headers=headers).status_code
    assert (me == 200) is ("errors" not in asked.json()), "REST and GraphQL disagree"
    return me == 200


def test_a_new_password_signs_out_everywhere_else(client):
    here, elsewhere = _auth(client), _auth(client)
    key = client.post("/api/v1/account/tokens", headers=here, json={"name": "ci"}).json()["token"]
    assert _is_signed_in(client, elsewhere)
    token = _change_password(client, here)["token"]
    assert not _is_signed_in(client, elsewhere)
    assert not _is_signed_in(client, here)
    # Whoever changed it goes on with the token in the answer, and API keys stay.
    assert _is_signed_in(client, {"Authorization": f"Bearer {token}"})
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {key}"}).status_code == 200


def test_an_api_key_gets_no_sign_in_for_a_new_password(client):
    """A sign-in asks for the second step. A key and the password alone don't make one."""
    key = client.post("/api/v1/account/tokens", headers=_auth(client), json={"name": "ci"}).json()["token"]
    assert _change_password(client, {"Authorization": f"Bearer {key}"}) == {"ok": True, "token": ""}


def test_sign_ins_from_before_they_knew_the_password_go_on(client):
    """So that an update signs nobody out."""
    from app.api.security import get_api_token_serializer
    from app.config import get_settings

    person = client.get("/api/v1/auth/me", headers=_auth(client)).json()["id"]
    old = get_api_token_serializer(get_settings()).dumps({"admin_user_id": person})
    assert _is_signed_in(client, {"Authorization": f"Bearer {old}"})


def test_panel_a_new_password_signs_out_everywhere_else(authenticated_client):
    client = authenticated_client
    elsewhere = dict(client.cookies)
    csrf = _extract_csrf(client.get("/account").text)
    changed = client.post(
        "/account/password",
        data={"current_password": PASSWORD, "new_password": NEW_PASSWORD,
              "confirm_password": NEW_PASSWORD, "csrf_token": csrf},
        follow_redirects=False,
    )
    page = client.get(changed.headers["location"], follow_redirects=False)
    assert page.status_code == 200 and "Other devices are signed out" in page.text
    client.cookies.clear()
    client.cookies.update(elsewhere)
    assert client.get("/account", follow_redirects=False).status_code == 303


def test_panel_a_session_from_before_the_update_ends_with_the_next_password(authenticated_client):
    """The cookie is made anew with every page, so it would never run out by itself."""
    import base64 as b64
    import json

    import itsdangerous

    from app.config import get_settings

    client, settings = authenticated_client, get_settings()
    signer = itsdangerous.TimestampSigner(settings.app_secret)
    held = json.loads(b64.b64decode(signer.unsign(client.cookies[settings.session_cookie_name])))
    held.pop("password_mark", None)
    client.cookies.clear()
    client.cookies.set(settings.session_cookie_name, signer.sign(b64.b64encode(json.dumps(held).encode())).decode())
    page = client.get("/account", follow_redirects=False)
    assert page.status_code == 200
    elsewhere = dict(page.cookies)
    client.cookies.clear()
    _change_password(client, _auth(client))
    client.cookies.update(elsewhere)
    assert client.get("/account", follow_redirects=False).status_code == 303
