"""What the panel asks GitHub as a GitHub App.

The app's key opens the repositories of everybody who connected one, so nothing here decides who
may have what: that is done where the installation and the repository come from, in
``app/modules/github/``. GitHub's own words and its tokens never leave this file in an error.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx

from app.config import get_settings
from app.services.http import ProviderAPIError, request_json
from app.services.oidc_keys import load_signing_key, now_ts
from app.services.refusals import Refused

logger = logging.getLogger(__name__)

API = "https://api.github.com"
WEB = "https://github.com"
# For tests: what answers in place of GitHub.
TRANSPORT: httpx.AsyncBaseTransport | None = None
_HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "tetra-host"}
_PAGE = 100
# A person who administers more than this sees a part of them.
MOST_REPOSITORIES = 5000


class GitHubProblem(Refused):
    """Something at GitHub didn't work. Its text is for people."""

    status_code = 409


class AccessGone(GitHubProblem):
    """GitHub no longer lets the panel at this: it was taken away there, or it is gone."""


class Suspended(GitHubProblem):
    """The account paused the panel's access, and can let it go on."""


class NotNow(GitHubProblem):
    """No answer, or too many questions. It says nothing about access."""

    status_code = 502


class SetupBroken(GitHubProblem):
    """GitHub doesn't know the panel's own key any more."""


GONE = "GitHub no longer lets the panel read this repository. Connect GitHub again in Settings."
PAUSED = "The panel's access is paused at GitHub. Its owner can let it go on there."
AWAY = "GitHub didn't answer as it should. Try again in a moment."


@dataclass(frozen=True, slots=True)
class AppKeys:
    client_id: str
    client_secret: str = field(repr=False)
    private_key: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class Administered:
    """A repository that the person who signed in administers."""

    id: int
    full_name: str
    private: bool
    default_branch: str
    pushed_at: datetime | None


@dataclass(frozen=True, slots=True)
class Installation:
    id: int
    account: str
    suspended: bool
    repositories: tuple[Administered, ...]
    left_out: int


def _time(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def _problem(exc: ProviderAPIError) -> GitHubProblem:
    said, code = exc.message.lower(), exc.status_code
    if exc.refused:
        return SetupBroken("GitHub doesn't accept the panel's key. A platform admin has to set up GitHub again.")
    if code == 403 and "suspended" in said:
        return Suspended(PAUSED)
    # 409 with "empty" is a repository without a commit: it has no branch that could be read.
    if code in {404, 422} or (code == 403 and "rate limit" not in said) or (code == 409 and "empty" in said):
        return AccessGone(GONE)
    return NotNow(AWAY)


class GitHubApp:
    def __init__(self, keys: AppKeys, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.keys, self.transport = keys, transport or TRANSPORT

    def _jwt(self) -> str:
        now = now_ts()
        # A little in the past, for a clock that is ahead. GitHub takes ten minutes at most.
        return load_signing_key(self.keys.private_key).sign_jwt(
            {"iat": now - 60, "exp": now + 480, "iss": self.keys.client_id}
        )

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=get_settings().request_timeout_seconds, transport=self.transport)

    async def _ask(self, method: str, path: str, bearer: str, **more: Any) -> Any:
        try:
            async with self._client() as client:
                return await request_json(
                    client, service="GitHub", method=method, url=f"{API}{path}", max_attempts=1,
                    headers={**_HEADERS, "Authorization": f"Bearer {bearer}"}, **more,
                )
        except ProviderAPIError as exc:
            logger.info("GitHub refused %s (%s)", path.partition("?")[0], exc.status_code)
            raise _problem(exc) from None

    async def _token(self, installation_id: int, **limits: Any) -> dict[str, Any]:
        try:
            bearer = self._jwt()
        except ValueError:
            raise SetupBroken("The panel's key for GitHub can't be read. A platform admin has to set up GitHub again.") from None
        return await self._ask(
            "POST", f"/app/installations/{int(installation_id)}/access_tokens", bearer, json_body=limits
        )

    async def token(self, installation_id: int, repository_id: int) -> tuple[str, str]:
        """What reads this one repository for an hour, and how the repository is called now. The name
        counts, and not one from before: after a renaming somebody else can have that."""
        made = await self._token(installation_id, repository_ids=[repository_id], permissions={"contents": "read"})
        found = made.get("repositories") or []
        if len(found) != 1 or found[0].get("id") != repository_id or not found[0].get("full_name"):
            raise AccessGone(GONE)
        return str(made["token"]), str(found[0]["full_name"])

    async def head(self, installation_id: int, repository_id: int, branch: str) -> str | None:
        """The newest commit of a branch. None when there is no such branch."""
        token, name = await self.token(installation_id, repository_id)
        try:
            found = await self._ask("GET", f"/repos/{name}/git/ref/heads/{_in_path(branch)}", token)
        except AccessGone:
            return None  # It could be read a moment ago, so it is the branch that isn't there.
        return str(found["object"]["sha"]) if isinstance(found, dict) and "object" in found else None

    async def readable(self, installation_id: int) -> set[int]:
        """The numbers of all repositories that the account gives the panel. All or an error: what is
        missing here is taken away from the teams."""
        token = (await self._token(installation_id, permissions={"metadata": "read"}))["token"]
        return {one["id"] async for one in self._pages("/installation/repositories", "repositories", token, whole=True)}

    async def _pages(self, path: str, what: str, bearer: str, *, whole: bool = False) -> AsyncIterator[dict[str, Any]]:
        seen = page = 0
        while True:
            page += 1
            found = await self._ask("GET", path, bearer, params={"per_page": _PAGE, "page": page})
            for one in found[what]:
                yield one
            seen += len(found[what])
            total = found.get("total_count") or 0
            if not found[what] or seen >= min(total, MOST_REPOSITORIES):
                if whole and seen < total:
                    raise NotNow(AWAY)
                return

    @asynccontextmanager
    async def person(self, code: str, verifier: str) -> AsyncIterator["Person"]:
        """Somebody who came back from GitHub, for as long as it takes to see what they administer.
        Their token is given back at the end and kept nowhere."""
        token = await self._exchange(code, verifier)
        try:
            yield Person(self, token)
        finally:
            await self._give_back(token)

    async def _exchange(self, code: str, verifier: str) -> str:
        said = {"client_id": self.keys.client_id, "client_secret": self.keys.client_secret, "code": code}
        if verifier:
            said["code_verifier"] = verifier
        try:
            async with self._client() as client:
                made = await request_json(
                    client, service="GitHub", method="POST", url=f"{WEB}/login/oauth/access_token",
                    headers=_HEADERS | {"Accept": "application/json"}, data=said, max_attempts=1,
                )
        except ProviderAPIError as exc:
            raise _problem(exc) from None
        # A code that is no good comes as a success with an error in it.
        if not isinstance(made, dict) or not made.get("access_token"):
            raise NotNow("GitHub didn't confirm who you are. Start again.")
        return str(made["access_token"])

    async def _give_back(self, token: str) -> None:
        try:
            async with self._client() as client:
                await client.request(
                    "DELETE", f"{API}/applications/{self.keys.client_id}/token", headers=_HEADERS,
                    auth=(self.keys.client_id, self.keys.client_secret), json={"access_token": token},
                )
        except httpx.HTTPError:
            logger.info("a person's GitHub token couldn't be given back; it ends by itself")


class Person:
    def __init__(self, app: GitHubApp, token: str) -> None:
        self._app, self._token = app, token

    async def login(self) -> str:
        return str((await self._app._ask("GET", "/user", self._token))["login"])

    async def installations(self) -> list[Installation]:
        """All of it or an error: half a list would look like repositories that were taken away.
        GitHub names also the repositories they can only read, and those aren't theirs to connect."""
        found, room = [], MOST_REPOSITORIES
        async for one in self._app._pages("/user/installations", "installations", self._token):
            suspended, mine, others = bool(one.get("suspended_at")), [], 0
            if not suspended and room > 0:
                path = f"/user/installations/{int(one['id'])}/repositories"
                async for repository in self._app._pages(path, "repositories", self._token):
                    if (repository.get("permissions") or {}).get("admin") is True:
                        mine.append(administered(repository))
                    else:
                        others += 1
            room -= len(mine) + others
            found.append(Installation(int(one["id"]), str(one["account"]["login"]), suspended, tuple(mine), others))
        return found


def administered(repository: dict[str, Any]) -> Administered:
    return Administered(
        id=int(repository["id"]), full_name=str(repository["full_name"]), private=bool(repository.get("private")),
        default_branch=str(repository.get("default_branch") or "main"), pushed_at=_time(repository.get("pushed_at")),
    )


def _in_path(branch: str) -> str:
    return str(httpx.URL(f"{API}/").copy_with(path=f"/{branch}").raw_path, "ascii").lstrip("/")


async def convert(code: str, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    """Changes the code of a new registration for the app and its keys. Works once."""
    if not code.isalnum() or len(code) > 200:
        raise NotNow("GitHub didn't confirm the registration. Start again.")
    try:
        async with httpx.AsyncClient(timeout=get_settings().request_timeout_seconds, transport=transport or TRANSPORT) as client:
            made = await request_json(
                client, service="GitHub", method="POST", url=f"{API}/app-manifests/{code}/conversions",
                headers=_HEADERS, max_attempts=1,
            )
    except ProviderAPIError:
        raise NotNow("GitHub didn't confirm the registration. Start again.") from None
    if not isinstance(made, dict) or not all(
        made.get(part) for part in ("id", "slug", "client_id", "client_secret", "webhook_secret", "pem")
    ):
        raise NotNow("GitHub didn't confirm the registration. Start again.")
    return made
