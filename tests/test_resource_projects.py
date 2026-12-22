"""Buckets and AI keys can belong to a project, the way cron jobs and uptime checks do."""

import asyncio

from app.db import session_scope
from app.services.project_links import project_id_of, unlink_project
from tests.deploy_fakes import host  # noqa: F401
from tests.plugin_people import team_id
from tests.reseller_fakes import providers  # noqa: F401
from tests.test_console_projects import shop  # noqa: F401


def test_a_bucket_and_a_key_made_into_a_project_carry_it(shop, providers):  # noqa: F811
    bucket = shop.call_api("POST", "/storage/buckets", {"name": "assets", "project": "shop"})
    assert bucket.status_code == 200, bucket.text
    key = shop.call_api("POST", "/ai/keys", {"label": "Chat", "limit": 20, "project": "shop"})
    assert key.status_code == 200, key.text
    loose = shop.call_api("POST", "/storage/buckets", {"name": "old"})
    assert loose.status_code == 200, loose.text

    buckets = {b["display_name"]: b["project"] for b in shop.call_api("GET", "/storage/buckets").json()}
    assert buckets == {"assets": "shop", "old": ""}
    keys = shop.call_api("GET", "/ai/keys").json()
    assert [(k["label"], k["project"]) for k in keys] == [("Chat", "shop")]


def test_another_teams_project_is_not_found(shop, providers):  # noqa: F811
    for path, body in (("/storage/buckets", {"name": "x"}), ("/ai/keys", {"label": "x"})):
        answer = shop.call_api("POST", path, {**body, "project": "shop"}, who=shop.people.other)
        assert answer.status_code == 404, answer.text
    assert providers.buckets == {} and providers.keys == {}


def test_deleting_the_project_leaves_them_in_none(shop, providers):  # noqa: F811
    shop.call_api("POST", "/storage/buckets", {"name": "assets", "project": "shop"})
    shop.call_api("POST", "/ai/keys", {"label": "Chat", "project": "shop"})

    async def unlink():
        async with session_scope() as session:
            await unlink_project(session, await project_id_of(session, await team_id("acme"), "shop"))

    asyncio.run(unlink())
    assert [b["project"] for b in shop.call_api("GET", "/storage/buckets").json()] == [""]
    assert [k["project"] for k in shop.call_api("GET", "/ai/keys").json()] == [""]
    assert len(providers.buckets) == 1 and len(providers.keys) == 1
