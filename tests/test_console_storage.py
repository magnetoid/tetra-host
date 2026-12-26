"""`/api/v1/console/projects/{slug}/storage` and `.../cards/storage`: a project's file storage."""

import asyncio

from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import TenantResource
from app.models.audit import AuditEvent
from app.modules.reseller.storage_service import _sanitize_bucket_name
from app.services.http import ProviderAPIError
from app.services.r2 import R2Client
from tests.deploy_fakes import host  # noqa: F401
from tests.plugin_people import team_id
from tests.reseller_fakes import providers  # noqa: F401
from tests.test_console_projects import shop  # noqa: F401


def test_a_bucket_is_made_and_its_credentials_are_shown_once(shop, providers):  # noqa: F811
    made = shop.call("POST", "/storage", {"name": "Assets"})
    assert made.status_code == 201, made.text
    body = made.json()
    bucket = body["bucket"]
    assert bucket["label"] == "Assets" and bucket["name"].endswith("-assets")
    assert bucket["endpoint"] == "https://acct123.r2.cloudflarestorage.com"
    assert body["accessKeyId"] == f"AK-{bucket['name']}"
    assert body["secretAccessKey"] == f"SK-{bucket['name']}"

    listed = shop.call("GET", "/storage").json()
    assert listed["configured"] is True and listed["unlinked"] == []
    assert listed["buckets"] == [bucket]
    assert "SK-" not in str(listed)

    async def activity():
        async with session_scope() as session:
            return [(e.action, e.details) for e in await session.scalars(select(AuditEvent))]

    logged = asyncio.run(activity())
    assert ("storage.create", "Assets") in logged
    assert "SK-" not in str(logged) and "AK-" not in str(logged)


def test_a_bucket_is_deleted_only_with_its_name_typed(shop, providers):  # noqa: F811
    name = shop.call("POST", "/storage", {"name": "Assets"}).json()["bucket"]["name"]
    refused = shop.call("DELETE", f"/storage/{name}", confirm="assets please")
    assert refused.status_code == 422
    assert refused.json()["detail"] == "Type the bucket's name, Assets, to delete it."
    assert name in providers.buckets
    assert shop.call("DELETE", f"/storage/{name}", confirm="Assets").status_code == 204
    assert providers.buckets == {} and shop.call("GET", "/storage").json()["buckets"] == []


def test_a_bucket_is_deleted_with_its_files(shop, providers):  # noqa: F811
    name = shop.call("POST", "/storage", {"name": "Assets"}).json()["bucket"]["name"]
    providers.buckets[name]["files"] = ["a.png", "b.png"]
    deleted = shop.call("DELETE", f"/storage/{name}", confirm="Assets")
    assert deleted.status_code == 204, deleted.text
    assert providers.buckets == {} and shop.call("GET", "/storage").json()["buckets"] == []


def test_a_bucket_that_couldnt_be_emptied_stays_listed(shop, providers):  # noqa: F811
    name = shop.call("POST", "/storage", {"name": "Assets"}).json()["bucket"]["name"]
    providers.buckets[name].update(files=["a.png", "b.png", "c.png"], in_one_go=2)

    def delete():
        answer = shop.call("DELETE", f"/storage/{name}", confirm="Assets")
        still = [b["name"] for b in shop.call("GET", "/storage").json()["buckets"]]
        return answer.status_code, answer.json()["detail"], still == [name]

    assert delete() == (409, "There are more files than can be deleted at once. Delete the bucket again to go on.", True)
    providers.buckets[name]["uploading"] = True
    assert delete() == (
        409, "All files are deleted, but something is still being uploaded. Stop the app that uses the bucket and "
        "try again. An unfinished upload goes away by itself in 7 days.", True,
    )


def test_files_go_only_when_the_name_was_typed(shop, providers):  # noqa: F811
    """The plain endpoint, behind the CLI, asks for no name, so it leaves the files."""
    name = shop.call("POST", "/storage", {"name": "Assets"}).json()["bucket"]["name"]
    providers.buckets[name]["files"] = ["a.png"]
    refused = shop.call_api("DELETE", f"/storage/buckets/{name}")
    assert (refused.status_code, refused.json()["detail"]) == (
        409, "This bucket has files. Empty it first, or delete it on its project's page, which deletes the files too.",
    )
    assert providers.buckets[name]["files"] == ["a.png"]


def test_a_bucket_of_no_project_is_offered_and_moved_here(shop, providers):  # noqa: F811
    old = shop.call_api("POST", "/storage/buckets", {"name": "old"}).json()["name"]
    listed = shop.call("GET", "/storage").json()
    assert listed["buckets"] == [] and [b["name"] for b in listed["unlinked"]] == [old]
    assert shop.call("POST", f"/storage/{old}/move").status_code == 200
    listed = shop.call("GET", "/storage").json()
    assert [b["name"] for b in listed["buckets"]] == [old] and listed["unlinked"] == []


def test_the_card_lists_the_projects_buckets(shop, providers):  # noqa: F811
    shop.call("POST", "/storage", {"name": "Assets"})
    shop.call("POST", "/storage", {"name": "Backups"})
    shop.call_api("POST", "/storage/buckets", {"name": "old"})
    assert shop.call("GET", "/cards/storage").json() == {"buckets": ["Assets", "Backups"]}


def test_a_member_can_look_but_not_change(shop, providers):  # noqa: F811
    member = shop.people.member
    name = shop.call("POST", "/storage", {"name": "Assets"}).json()["bucket"]["name"]
    assert shop.call("GET", "/storage", who=member).status_code == 200
    assert shop.call("POST", "/storage", {"name": "x"}, who=member).status_code == 403
    assert shop.call("DELETE", f"/storage/{name}", who=member, confirm="Assets").status_code == 403
    assert name in providers.buckets


def test_another_teams_bucket_is_not_found(shop, providers):  # noqa: F811
    async def theirs():
        async with session_scope() as session:
            session.add(TenantResource(
                tenant_id=await team_id("other"), provider="cloudflare", resource_type="bucket",
                external_id="their-bucket", display_name="Theirs",
            ))

    asyncio.run(theirs())
    assert shop.call("GET", "/storage").json()["unlinked"] == []
    assert shop.call("DELETE", "/storage/their-bucket", confirm="Theirs").status_code == 404
    assert shop.call("POST", "/storage/their-bucket/move").status_code == 404


def test_without_r2_it_says_so_and_makes_nothing(shop, providers, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "cloudflare_account_id", "")
    listed = shop.call("GET", "/storage").json()
    assert listed["configured"] is False and listed["buckets"] == []
    refused = shop.call("POST", "/storage", {"name": "Assets"})
    assert refused.status_code == 503
    assert refused.json()["detail"] == "File storage isn't set up on this platform yet."


def test_a_refusal_from_cloudflare_records_nothing(shop, providers):  # noqa: F811
    providers.down = True
    refused = shop.call("POST", "/storage", {"name": "Assets"})
    assert refused.status_code == 502 and refused.json()["detail"] == "The provider is not answering."
    assert shop.call("GET", "/storage").json()["buckets"] == []


def test_a_bucket_whose_credentials_fail_is_not_left_behind(shop, providers, monkeypatch):  # noqa: F811
    async def refuse(self, bucket_name, *, label):
        raise ProviderAPIError(service="Cloudflare", message="No token for you.", status_code=403)

    monkeypatch.setattr(R2Client, "create_bucket_credentials", refuse)
    refused = shop.call("POST", "/storage", {"name": "Assets"})
    assert refused.status_code == 403 and refused.json()["detail"] == "No token for you."
    assert providers.buckets == {} and shop.call("GET", "/storage").json()["buckets"] == []


def test_a_bucket_already_gone_at_cloudflare_can_be_deleted(shop, providers, monkeypatch):  # noqa: F811
    name = shop.call("POST", "/storage", {"name": "Assets"}).json()["bucket"]["name"]
    providers.buckets.clear()

    async def no_such_account(self, name):
        raise ProviderAPIError(service="Cloudflare R2", message="Could not route", status_code=404, code=7003)

    with monkeypatch.context() as m:
        m.setattr(R2Client, "delete_bucket", no_such_account)
        assert shop.call("DELETE", f"/storage/{name}", confirm="Assets").status_code == 404
    assert len(shop.call("GET", "/storage").json()["buckets"]) == 1

    assert shop.call("DELETE", f"/storage/{name}", confirm="Assets").status_code == 204
    assert shop.call("GET", "/storage").json()["buckets"] == []
    assert shop.call("POST", "/storage", {"name": "Assets"}).status_code == 201


def test_names_in_another_script_make_different_buckets(shop, providers):  # noqa: F811
    made = [shop.call("POST", "/storage", {"name": n}) for n in ("Слике", "Документи")]
    assert [m.status_code for m in made] == [201, 201]
    assert [m.json()["bucket"]["label"] for m in made] == ["Слике", "Документи"]
    assert len(providers.buckets) == 2


def test_a_long_name_doesnt_end_in_a_hyphen():
    name = _sanitize_bucket_name("12345678-aa", "a" * 39 + " and more")
    assert name == "12345678-" + "a" * 39
    assert _sanitize_bucket_name("12345678-aa", "Menu photos") == "12345678-menu-photos"
