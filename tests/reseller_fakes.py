"""Cloudflare R2 and OpenRouter as tests see them: nothing leaves the machine."""

from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.services.http import ProviderAPIError
from app.services.openrouter import OpenRouterClient
from app.services.r2 import R2Client


@pytest.fixture
def providers(monkeypatch):
    """R2 and OpenRouter configured, answered from memory. ``down`` makes both refuse."""
    settings = get_settings()
    for name, value in {
        "enable_provider_actions": True,
        "cloudflare_api_token": "cf-token",
        "cloudflare_account_id": "acct123",
        "cloudflare_r2_permission_group_id": "group",
        "openrouter_provisioning_key": "mgmt",
    }.items():
        monkeypatch.setattr(settings, name, value)
    state = SimpleNamespace(buckets={}, keys={}, down=False, made=0)

    def refuse() -> None:
        if state.down:
            raise ProviderAPIError(
                service="Provider", message="The provider is not answering.", status_code=502
            )

    async def create_bucket(self, name):
        refuse()
        state.buckets[name] = {"name": name}
        return {"name": name}

    async def delete_bucket(self, name):
        refuse()
        if name not in state.buckets:
            raise ProviderAPIError(
                service="Cloudflare R2", status_code=404, code=10006,
                message="The specified bucket does not exist.",
            )
        if state.buckets[name].get("files") or state.buckets[name].get("uploading"):
            raise ProviderAPIError(
                service="Cloudflare R2", status_code=409, code=10008,
                message="The bucket you tried to delete is not empty",
            )
        state.buckets.pop(name, None)

    async def delete_files(self, name, *, seconds):
        """``in_one_go``: how many files there is time for."""
        files = state.buckets[name].get("files", [])
        del files[:state.buckets[name].get("in_one_go", 1000)]
        return not files

    async def create_bucket_credentials(self, bucket_name, *, label):
        return {"access_key_id": f"AK-{bucket_name}", "secret_access_key": f"SK-{bucket_name}"}

    async def create_key(self, name, *, limit=None, limit_reset=None):
        refuse()
        state.made += 1
        key_hash = f"h{state.made}"
        data = {"hash": key_hash, "label": name, "name": name, "limit": limit, "usage": 0.0,
                "usage_monthly": 0.0, "disabled": False, "limit_reset": limit_reset}
        state.keys[key_hash] = data
        return {"key": f"sk-or-v1-secret-{state.made}", "data": dict(data)}

    async def get_key(self, key_hash):
        refuse()
        return dict(state.keys[key_hash])

    async def update_key(self, key_hash, *, limit=None, limit_reset=None, disabled=None):
        refuse()
        data = state.keys[key_hash]
        if limit is not None:
            data["limit"] = limit
        if limit_reset is not None:
            data["limit_reset"] = limit_reset
        if disabled is not None:
            data["disabled"] = disabled
        return dict(data)

    async def delete_key(self, key_hash):
        refuse()
        if state.keys.pop(key_hash, None) is None:
            raise ProviderAPIError(service="OpenRouter", message="API key not found", status_code=404)

    for name, fake in {
        "create_bucket": create_bucket, "delete_bucket": delete_bucket, "delete_files": delete_files,
        "create_bucket_credentials": create_bucket_credentials,
    }.items():
        monkeypatch.setattr(R2Client, name, fake)
    for name, fake in {
        "create_key": create_key, "get_key": get_key, "update_key": update_key,
        "delete_key": delete_key,
    }.items():
        monkeypatch.setattr(OpenRouterClient, name, fake)
    return state
