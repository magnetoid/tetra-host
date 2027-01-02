"""A GitHub for tests: accounts that installed the panel's app, people, and repositories."""

import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from urllib.parse import parse_qs

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

PEM = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()
).decode()
SECRET = "the-webhook-secret"


@dataclass
class Repo:
    id: int
    name: str
    private: bool = True
    branches: dict[str, str] = field(default_factory=lambda: {"main": "1" * 40})
    # By GitHub login: admin, push or pull. Left out: the field is missing.
    people: dict[str, str] = field(default_factory=dict)


class FakeGitHub:
    """``installed`` is which account gave the app which repositories. ``signed_in`` is who comes
    back from GitHub with the next code. ``answers`` overrides a path with a status and a text."""

    def __init__(self) -> None:
        self.repos: dict[int, Repo] = {}
        self.installed: dict[int, SimpleNamespace] = {}
        self.signed_in = "ada"
        self.answers: dict[str, tuple[int, str]] = {}
        self.asked: list[httpx.Request] = []
        self.given_back: list[str] = []
        self.missing = 0  # How many more there are than it lists.

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.answer)

    def repo(self, number: int, name: str, **more) -> Repo:
        self.repos[number] = Repo(number, name, **more)
        return self.repos[number]

    def install(self, number: int, account: str, *repos: int) -> None:
        self.installed[number] = SimpleNamespace(account=account, repos=list(repos), suspended=False)

    def paths(self, method: str = "") -> list[str]:
        return [r.url.path for r in self.asked if not method or r.method == method]

    def _shown(self, repo: Repo, login: str = "") -> dict:
        may = repo.people.get(login)
        rights = {} if may is None else {
            "permissions": {"admin": may == "admin", "push": may in {"admin", "push"}, "pull": True}
        }
        return {
            "id": repo.id, "full_name": repo.name, "private": repo.private, "pushed_at": "2027-01-02T09:00:00Z",
            "default_branch": next(iter(repo.branches), "main"), **rights,
        }

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request)
        path, parts = request.url.path, request.url.path.strip("/").split("/")
        for start, (status, text) in self.answers.items():
            if path.startswith(start) and (page := request.url.params.get("page", "1")) and (
                "?" not in start or start.endswith(f"page={page}")
            ):
                return httpx.Response(status, json={"message": text})
        bearer = request.headers.get("authorization", "").removeprefix("Bearer ")
        page, size = int(request.url.params.get("page", 1)), int(request.url.params.get("per_page", 30))

        def listed(name: str, all_of_it: list) -> httpx.Response:
            return httpx.Response(200, json={
                "total_count": len(all_of_it) + self.missing, name: all_of_it[(page - 1) * size : page * size]
            })

        if path == "/login/oauth/access_token":
            code = parse_qs(request.content.decode())["code"][0]
            if code == "bad":
                return httpx.Response(200, json={"error": "bad_verification_code"})
            return httpx.Response(200, json={"access_token": f"ghu_{self.signed_in}", "refresh_token": "ghr_never"})
        if parts[0] == "app-manifests":
            return httpx.Response(201, json={
                "id": 77, "slug": "tetra-panel-x1", "name": "Tetra panel x1", "owner": {"login": "acme"},
                "client_id": "Iv1.abc", "client_secret": "client-secret", "webhook_secret": SECRET, "pem": PEM,
            })
        if parts[0] == "applications":
            self.given_back.append(json.loads(request.content)["access_token"])
            return httpx.Response(204)
        if path == "/user":
            return httpx.Response(200, json={"login": bearer.removeprefix("ghu_")})
        if path == "/user/installations":
            login = bearer.removeprefix("ghu_")
            return listed("installations", [
                {"id": number, "account": {"login": one.account}, "suspended_at": "2027-01-01T00:00:00Z" if one.suspended else None}
                for number, one in self.installed.items()
                if any(login in self.repos[r].people for r in one.repos if r in self.repos) or login == one.account
            ])
        if path.startswith("/user/installations/"):
            login, one = bearer.removeprefix("ghu_"), self.installed[int(parts[2])]
            return listed("repositories", [
                self._shown(self.repos[r], login) for r in one.repos if login in self.repos[r].people
            ])
        if path.startswith("/app/installations/"):
            one = self.installed.get(int(parts[2]))
            wanted = json.loads(request.content).get("repository_ids")
            if one is None:
                return httpx.Response(404, json={"message": "Not Found"})
            if one.suspended:
                return httpx.Response(403, json={"message": "This installation has been suspended"})
            if wanted is not None and not set(wanted) <= set(one.repos) & set(self.repos):
                return httpx.Response(422, json={"message": "There is at least one repository that does not exist"})
            number = wanted[0] if wanted else 0
            return httpx.Response(201, json={
                "token": f"ghs_{parts[2]}_{number}", "expires_at": "2027-01-02T10:00:00Z",
                **({"repositories": [self._shown(self.repos[number])]} if wanted else {}),
            })
        if path == "/installation/repositories":
            one = self.installed[int(bearer.split("_")[1])]
            return listed("repositories", [self._shown(self.repos[r]) for r in one.repos if r in self.repos])
        if parts[0] == "repos":
            repo = next((r for r in self.repos.values() if r.name == "/".join(parts[1:3])), None)
            sha = repo and repo.branches.get("/".join(parts[6:]))
            return httpx.Response(200, json={"object": {"sha": sha}}) if sha else httpx.Response(404, json={"message": "Not Found"})
        raise AssertionError(f"nobody should ask for {request.method} {path}")


def set_up_by(client, platform, **more) -> None:
    """A platform admin registers the panel's app."""
    went = client.post("/api/v1/admin/github/setup", headers=platform, json=more)
    assert went.status_code == 200, went.text
    answer = client.post(
        "/api/v1/admin/github/setup/finish", headers=platform,
        json={"code": "abc", "state": state_of(went.json()["address"])},
    )
    assert answer.status_code == 200, answer.text


def state_of(address: str) -> str:
    return parse_qs(address.partition("?")[2])["state"][0]


def connect_by(client, who, github: "FakeGitHub", login: str = "ada", **more) -> httpx.Response:
    """Somebody signs in at GitHub as ``login`` and comes back."""
    github.signed_in = login
    went = client.post("/api/v1/github/connect", headers=who, json=more)
    assert went.status_code == 200, went.text
    return client.post(
        "/api/v1/github/connect/finish", headers=who, json={"code": "good", "state": state_of(went.json()["address"])}
    )
