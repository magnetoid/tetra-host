from datetime import datetime

from pydantic import Field

from app.models.workspace import ENV_PRODUCTION
from app.modules.console.view import Out


class SetupOut(Out):
    ready: bool
    # Why it can't be set up.
    problem: str
    name: str = ""
    owner: str = ""
    address: str = ""
    made_at: datetime | None = None
    # When GitHub sent something last.
    heard_at: datetime | None = None
    # GitHub no longer takes the panel's key.
    broken: bool = False
    # The panel has another address now than the one GitHub was told.
    moved: bool = False
    teams: int = 0
    apps: int = 0


class SetupIn(Out):
    organization: str = Field(default="", max_length=39)
    # That every team which is connected now loses its connection.
    replace: bool = False


class ToGitHubOut(Out):
    """Where the browser goes, and the form field ``manifest`` that it posts there. Without one it
    just goes there."""

    address: str
    manifest: str = ""


class CameBackIn(Out):
    code: str = Field(min_length=1, max_length=200)
    state: str = Field(min_length=1, max_length=200)


class ConnectIn(Out):
    # The page of the console to come back to.
    back_to: str = Field(default="", max_length=500)
    # To choose more repositories, or another account, instead of only signing in.
    choose: bool = False


class ConnectedOut(Out):
    back_to: str
    # Where the browser has to go on to, because nothing was given to the panel yet.
    install: str = ""
    # GitHub gave the panel no repository that this person administers.
    nothing: bool = False


class ConnectionOut(Out):
    id: str
    account: str
    connected_by: str
    github_login: str
    connected_at: datetime
    suspended: bool
    repositories: int
    # Repositories that weren't taken, because nobody who connected administers them.
    left_out: int
    # Names of the apps that are made from them.
    apps: list[str]


class GitHubOut(Out):
    ready: bool
    connections: list[ConnectionOut]


class RepositoryOut(Out):
    id: int
    name: str
    private: bool
    default_branch: str
    pushed_at: datetime | None
    # Whether an app can be made from it now. If not, the list has to be refreshed first.
    fresh: bool
    apps: list[str]


class RepositoriesOut(Out):
    repositories: list[RepositoryOut]
    total: int
    page: int
    pages: int


class AppIn(Out):
    repository_id: int = Field(ge=1, le=2**53)
    name: str = Field(max_length=200)
    # The slug of a project that is there. Left out, a new one is made with the app's name.
    project: str = Field(default="", max_length=200)
    environment: str = Field(default=ENV_PRODUCTION, max_length=200)
    # Left out, the repository's own main branch.
    branch: str = Field(default="", max_length=120)
    pushes: bool = True
    previews: bool = False


class AppGitHubIn(Out):
    pushes: bool = True
    previews: bool = False


class CanLinkOut(Out):
    # Whether the list of repositories is new enough, or GitHub has to be connected again first.
    fresh: bool


class AppGitHubOut(Out):
    # Whether GitHub is set up on this panel.
    ready: bool
    linked: bool
    # owner/name at GitHub, "" when the app's code is somewhere else.
    repository: str = ""
    # Why its code can't be read now.
    problem: str = ""
    # Why the last push did nothing.
    note: str = ""
    pushes: bool = False
    previews: bool = False
    # For an app that isn't linked: the team may read its repository, so it can be.
    can_link: CanLinkOut | None = None
    # The app's own webhooks that were switched off just now. They can be deleted at GitHub.
    old_webhooks: list[str] = []
