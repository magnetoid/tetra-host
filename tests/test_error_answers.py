"""What `/api/v1` answers when a service refuses or something it needs fails (app/api/errors.py)."""

import os

import pytest

from app.modules.apps.service import AppsService
from app.modules.workspaces.service import WorkspaceError
from app.services.builder import BuildError
from app.services.docker_engine import DockerEngineError
from app.services.http import ProviderAPIError


@pytest.fixture
def ask(client, monkeypatch):
    """The answer to a request whose service fails with ``error``."""
    login = client.post("/api/v1/auth/login", json={
        "email": os.environ["ADMIN_BOOTSTRAP_EMAIL"], "password": os.environ["ADMIN_BOOTSTRAP_PASSWORD"],
    })
    token = login.json()["token"]

    def get(error: Exception, method=(AppsService, "list_catalog"), path="/api/v1/apps/catalog"):
        async def fails(self, *args, **kwargs):
            raise error

        monkeypatch.setattr(*method, fails)
        answer = client.get(path, headers={"Authorization": f"Bearer {token}"})
        return answer.status_code, answer.json()["detail"]

    return get


def test_a_provider_that_refuses_is_passed_on_with_its_status_and_words(ask):
    # Its own number for the mistake isn't an HTTP status.
    error = ProviderAPIError(service="Cloudflare", message="It exists already.", status_code=400, code=81057)

    assert ask(error) == (400, "It exists already.")


@pytest.mark.parametrize("status", [None, 200])
def test_a_provider_whose_answer_is_no_use_is_a_failure(ask, status):
    error = ProviderAPIError(service="Mailcow", message="Mailcow returned invalid JSON.", status_code=status)

    assert ask(error) == (502, "Mailcow returned invalid JSON.")


@pytest.mark.parametrize("kind", [DockerEngineError, BuildError])
def test_the_engine_says_which_status_fits_or_502(ask, kind):
    assert ask(kind(message="App not found.", code=404)) == (404, "App not found.")
    assert ask(kind(message="Docker didn't answer.")) == (502, "Docker didn't answer.")


def test_no_endpoint_has_to_translate_an_error_itself(ask):
    apps = {"method": (AppsService, "list_installed_for_tenant"), "path": "/api/v1/apps"}

    assert ask(WorkspaceError("Remove its apps first.", 409), **apps) == (409, "Remove its apps first.")
    assert ask(DockerEngineError(message="No room.", code=507), **apps) == (507, "No room.")
