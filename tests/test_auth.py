import re

import pytest


def extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match is not None
    return match.group(1)


def test_login_rejects_invalid_credentials(client):
    login_page = client.get("/auth/login")
    assert login_page.headers["cache-control"] == "no-store"
    csrf_token = extract_csrf_token(login_page.text)
    response = client.post(
        "/auth/login",
        data={
            "email": "admin@example.com",
            "password": "wrong-password",
            "csrf_token": csrf_token,
            "next_url": "/dashboard",
        },
    )
    assert response.status_code == 401
    assert "Invalid credentials." in response.text


def test_login_and_logout_flow(client):
    login_page = client.get("/auth/login")
    csrf_token = extract_csrf_token(login_page.text)
    response = client.post(
        "/auth/login",
        data={
            "email": "admin@example.com",
            "password": "supersecurepassword",
            "csrf_token": csrf_token,
            "next_url": "/dashboard",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/dashboard"
    assert client.cookies.get("tetra_host_session")

    dashboard = client.get("/dashboard")
    assert dashboard.status_code == 200
    assert 'action="/auth/logout"' in dashboard.text  # logout affordance present

    page_token = extract_csrf_token(dashboard.text)
    logout_response = client.post(
        "/auth/logout",
        data={"csrf_token": page_token},
        follow_redirects=False,
    )
    assert logout_response.status_code == 303
    assert logout_response.headers["location"] == "/auth/login"


@pytest.mark.parametrize(("next_url", "leads_to"), [
    ("/projects?x=1", "/projects?x=1"),
    ("/projects%3Fx=1", "/projects?x=1"),
    ("//evil.example", "/dashboard"),
    ("/%2Fevil.example", "/dashboard"),
    ("/\\evil.example", "/dashboard"),
    ("/%5Cevil.example", "/dashboard"),
    # A browser leaves these out, and reads //evil.example.
    ("/%09/evil.example", "/dashboard"),
    ("/%0D%0A/evil.example", "/dashboard"),
    ("https://evil.example", "/dashboard"),
    ("", "/dashboard"),
])
def test_signing_in_leads_to_a_page_of_this_panel(client, next_url, leads_to):
    answer = client.post(
        "/auth/login",
        data={
            "email": "admin@example.com",
            "password": "supersecurepassword",
            "csrf_token": extract_csrf_token(client.get("/auth/login").text),
            "next_url": next_url,
        },
        follow_redirects=False,
    )
    assert (answer.status_code, answer.headers["location"]) == (303, leads_to)
