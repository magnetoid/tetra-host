"""Every change leaves an event in the audit log, whichever way it comes in, or says here why not."""

import asyncio
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.db import session_scope
from app.main import app
from app.models import TenantResource, WorkspaceProject
from app.models.tenant_resource import PROVIDER_CLOUDFLARE, RESOURCE_TYPE_DNS_ZONE
from app.services.cloudflare import CloudflareClient, CloudflareZone
from app.services.hetzner import HetznerClient, HetznerServer
from app.services.mailcow import MailcowClient
from app.services.plugin_state import PluginStateService
from tests.plugin_people import seed_people, sign_in, team_id
from tests.reseller_fakes import providers  # noqa: F401
from tests.test_audit_sign_in import events

# A new way to change something goes into one of these lists on purpose: with how its event begins, or
# with why it leaves none.
LEAVES = [
    (r"POST /admin/github/setup/finish$", "github_app.setup"),
    (r"POST /github/connect/finish$", "github_app.connect"),
    (r"DELETE /github/connections/", "github_app.disconnect"),
    (r"POST /github/apps$", "github_app.link"),
    (r"PUT /console/projects/\{slug\}/github$", "github_app."),
    (r"DELETE /console/projects/\{slug\}/github$", "github_app.unlink"),
    (r"POST (/api/v1)?/auth/login$", "auth.sign_in"),
    (r"POST (/api/v1)?/auth/logout$", "auth.sign_out"),
    (r"POST /auth/reset$", "auth.password_reset"),
    (r"POST /auth/signup$", "account.create"),
    (r"POST /auth/sso/callback$", "auth.sign_in"),
    (r"POST /auth/accept-invite$", "team.join"),
    (r"PATCH /account$", "account.update"),
    (r"PUT /account/photo$", "account.update"),
    (r"POST /account/profile$", "account.update"),
    (r"POST /account/password$", "auth.password_change"),
    (r"POST /account/2fa/enable$", "account.2fa_enable"),
    (r"POST /account/2fa/disable$", "account.2fa_disable"),
    (r"\w+ /account/tokens(/\{token_id\})?$", "api_token."),
    (r"(POST /account/notifications|DELETE /account/notifications/\{channel_id\})$", "notification."),
    (r"(POST /account/monitors|DELETE /account/monitors/\{monitor_id\})$", "uptime."),
    (r"\w+ /console/projects/\{slug\}/uptime(/|$)", "uptime."),
    (r"\w+ /(sso)$", "sso."),
    (r"\w+ /team/(invites|members)(/|$)", "team."),
    (r"PATCH /console/team$", "team.rename"),
    (r"POST /admin/accounts$", "account.create"),
    (r"\w+ /admin/accounts/\{slug\}/", "team."),
    (r"\w+ /tenants(/\{tenant_slug\}/(activate|deactivate|approve|reactivate|reject|suspend))?$", "tenant."),
    (r"PUT /tenants/\{tenant_slug\}/plan$", "tenant.plan"),
    (r"POST /tenant-(admins|resources)$", "tenant."),
    (r"POST /admin/(tenants|admins|resources)(/|$)", "tenant."),
    (r"\w+ (/admin)?/plugins/\{key\}$", "plugin.switch_"),
    (r"PATCH /plugins/\{key\}/settings$", "plugin.settings"),
    (r"PUT /marketplace/popular/hidden$", "marketplace."),
    (r"PUT /admin/mail$", "mail.setup"),
    (r"\w+ /admin/backups/", "backup."),
    (r"(POST /backups|PUT /backups/plan|POST /backups/\{backup_id\}/restore)$", "backup."),
    (r"(POST|PATCH) /plans", "plan."),
    (r"POST /billing/credits$", "credit.add"),
    (r"PUT /billing/pricing/\{offering_key\}$", "price.change"),
    (r"\w+ /infra/servers(/|$)", "server."),
    (r"\w+ /ai/keys(/|$)", "ai."),
    (r"\w+ /console/projects/\{slug\}/ai-access(/|$)", "ai."),
    (r"\w+ /storage/buckets(/|$)", "storage."),
    (r"\w+ /console/projects/\{slug\}/storage(/|$)", "storage."),
    (r"POST /cloudflare/zones/\{zone_id\}/", "cloudflare."),
    (r"\w+ /jobs(/|$)", "cron."),
    (r"\w+ /console/projects/\{slug\}/cron-jobs(/|$)", "cron."),
    (r"\w+ /console/ai-apps(/approve|/\{key_id\})?$", "mcp."),
    (r"POST /apps/install$", "app.install"),
    (r"DELETE /apps/\{project\}$", "app.remove"),
    (r"POST /apps/\{project\}/(start|stop|restart)$", "app."),
    (r"\w+ /apps/\{project\}/volumes(/|$)", "app.volume_"),
    (r"(POST /console/projects|PATCH /console/projects/\{slug\}/settings/general|DELETE /console/projects/\{slug\})$", "project."),
    (r"\w+ /teams/\{team\}/projects(/\{project\})?$", "project."),
    (r"\w+ /teams/\{team\}/projects/\{project\}/environments(/|$)", "environment."),
    (r"POST /teams/\{team\}/apps/\{app_id\}/move$", "app.move"),
    (r"\w+ /console/projects/\{slug\}/environments(/|$)", "environment."),
    (r"POST /console/projects/\{slug\}/(apps|deploy)$", "deploy."),
    (r"POST /console/projects/\{slug\}/make-live$", "deploy.make_live"),
    (r"POST /console/projects/\{slug\}/deployments/\{deployment_id\}/cancel$", "deploy.cancel"),
    (r"POST /console/projects/\{slug\}/deployments/\{deployment_id\}/rollback$", "deploy.rollback"),
    (r"DELETE /console/projects/\{slug\}/services/\{service_id\}$", "app.remove"),
    (r"POST /console/projects/\{slug\}/services/\{service_id\}/move$", "app.move"),
    (r"DELETE /console/projects/\{slug\}/kept-data/\{kept_id\}$", "app.data_delete"),
    (r"PATCH /console/projects/\{slug\}/settings/\{section\}$", "app.settings"),
    (r"\w+ /console/projects/\{slug\}/settings/git/pushes$", "app.pushes."),
    (r"\w+ /console/projects/\{slug\}/variables(/|$)", "app.variables."),
    (r"POST /console/projects/\{slug\}/domains$", "domain.add"),
    (r"\w+ /console/projects/\{slug\}/dns/", "dns.project_"),
    (r"\w+ /console/projects/\{slug\}/mail/", "mail.project_"),
    (r"\w+ /databases(/|$)", "database."),
    (r"POST /deploys/git$", "deploy.start"),
    (r"POST /deploys/\{project\}/redeploy$", "deploy.again"),
    (r"POST /deploys/\{deployment_id\}/cancel$", "deploy.cancel"),
    (r"POST /deploys/\{deployment_id\}/rollback$", "deploy.rollback"),
    (r"\w+ /deploys/\{project\}/env(/|$)", "app.variables."),
    (r"PATCH /deploys/\{project\}/settings$", "app.settings"),
    (r"\w+ /deploy-hooks(/|$)", "deploy_hook."),
    (r"DELETE /previews/", "preview.delete"),
    (r"\w+ /repositories/(key|host)$", "deploy_key."),
    (r"\w+ /dns/", "dns."),
    (r"\w+ /domains(/|$)", "domain."),
    (r"POST /mail/mailboxes/\{address\}/restore$", "mail.restore"),
    (r"\w+ /mail/(?!mailboxes/\{address\}/restore)", "mail."),
    (r"POST /importers/", "import."),
]
LEAVES_NONE = [
    (r"POST /(admin/)?github/(setup|connect)$", "Somebody goes to GitHub. What they come back with leaves one."),
    (r"POST /auth/forgot$", "It only mails a link. The new password leaves one."),
    (r"POST /account/2fa/setup$", "Nothing is on until a code is checked, which leaves one."),
    (r"POST /account/notifications/\{channel_id\}/test$", "A trial message."),
    (r"POST /account/monitors/\{monitor_id\}/check$", "It looks at the address now instead of in a minute."),
    (r"POST /admin/mail/test$", "A trial message."),
    (r"POST /repositories/check$", "A question."),
    (r"\w+ /console/projects/\{slug\}/map/places$", "Where the cards of a map are."),
    (r"POST /webhooks/github(/|-app$)", "A push. Nobody of the team did it, and the deployment says so."),
    (r"POST /ai/chat$", "What an app asks a model. The spending is counted for itself."),
    (r"POST /oidc/token$", "Mailcow takes the sign-in that the panel gave it."),
    (r"POST /graphql$", "It only reads."),
]
API = "/api/v1"


def writes() -> list[str]:
    return [
        f"{method.upper()} {path.removeprefix(API)}"
        for path, item in app.openapi()["paths"].items()
        for method in item
        if method in {"post", "put", "patch", "delete"}
    ]


def test_every_write_is_sorted():
    patterns = [pattern for pattern, _ in LEAVES + LEAVES_NONE]
    wrong = {
        write: hits for write in writes()
        if len(hits := [p for p in patterns if re.match(p, write)]) != 1
    }
    assert wrong == {}, "put each of these in LEAVES or LEAVES_NONE, not in both"
    assert [p for p in patterns if not any(re.match(p, write) for write in writes())] == []


def test_each_leaves_what_it_says():
    """The words are written somewhere. That they are written there, the tests of each area show."""
    code = "".join(path.read_text() for path in Path("app/modules").rglob("*.py"))
    code += "".join(path.read_text() for path in Path("app/services").glob("*.py"))
    assert {begin for _, begin in LEAVES if f'"{begin}' not in code} == set()


# Written with a part that is worked out: the console needs a sentence for each of these too.
WORKED_OUT = {
    *(f"app.volume_{done}" for done in ("move", "attach", "detach")),
    *(f"database.{done}" for done in ("start", "stop", "restart")),
    *(f"import.{done}" for done in ("stage", "cutover", "rollback", "finalize")),
    *(f"mail.held_{done}" for done in ("learnham", "learnspam")),
    *(f"tenant.{done}" for done in ("approve", "reject", "suspend", "reactivate")),
}
# These look like an event's name, and are something else: texts of emails, prices, files, places in a manifest.
NOT_EVENTS = {
    "account.ready", "account.refused", "ai.usage", "backup.copy_late", "backup.failed", "import.txt",
    "mail.mail", "mail.mailbox", "storage.storage", "uptime.alerts", "uptime.uptime",
}


def test_every_action_has_words():
    """The console says each event in a sentence, and a new one may not come out as its name."""
    areas = "|".join(sorted({begin.split(".")[0] for _, begin in LEAVES}))
    written = {
        name
        for folder, which in (("app/modules", "**/*.py"), ("app/services", "*.py"))
        for path in Path(folder).glob(which)
        for name in re.findall(rf'"((?:{areas})\.[a-z0-9_.]*[a-z0-9])"', path.read_text())
    }
    words = Path("apps/console/src/plugins/core/activity-words.ts").read_text()
    said = set(re.findall(r'^  "([a-z0-9_.]+)":', words, re.MULTILINE))
    assert (written - NOT_EVENTS | WORKED_OUT) - said == set(), "say these in activity-words.ts, or put them in NOT_EVENTS"
    assert said - written - WORKED_OUT == set(), "nothing writes these any more"


@pytest.fixture
def acme(client):
    """The team has a project, ``shop``, and the zone acme.example."""
    people = seed_people(client)

    async def seed() -> str:
        team = await team_id("acme")
        async with session_scope() as session:
            session.add(WorkspaceProject(tenant_id=team, slug="shop", name="Shop"))
            session.add(TenantResource(
                tenant_id=team, provider=PROVIDER_CLOUDFLARE, resource_type=RESOURCE_TYPE_DNS_ZONE,
                external_id="z1", display_name="acme.example",
            ))
        return team

    team = asyncio.run(seed())

    def call(method: str, path: str, body=None, who=people.owner):
        answer = client.request(method, API + path, headers=who, json=body)
        assert answer.status_code < 300, answer.text
        return answer.json()

    return SimpleNamespace(call=call, people=people, team=team, client=client)


def left() -> list[tuple[str, str, str]]:
    return [event[1:] for event in events()]


def test_cron_jobs(acme):
    """The same events as from the project's page, which shows them too."""
    job = {"name": "nightly", "cron": "0 3 * * *", "url": "https://acme.example/x"}
    linked = acme.call("POST", "/jobs", {**job, "project": "shop"})["id"]
    loose = acme.call("POST", "/jobs", {**job, "name": "loose"})["id"]
    acme.call("PATCH", f"/jobs/{linked}", {"enabled": False})
    acme.call("DELETE", f"/jobs/{loose}")
    assert left() == [
        ("cron.create", f"{acme.team}/shop", "nightly, 0 3 * * *"),
        ("cron.create", acme.team, "loose, 0 3 * * *"),
        ("cron.change", f"{acme.team}/shop", "nightly"),
        ("cron.delete", acme.team, "loose"),
    ]
    seen = acme.call("GET", "/console/activity?project=shop")["events"]
    assert [e["action"] for e in seen] == ["cron.change", "cron.create"]


def test_uptime_checks(acme):
    check = {"name": "Front", "url": "https://acme.example"}
    made = acme.call("POST", "/account/monitors", {**check, "project": "shop"})["id"]
    acme.call("DELETE", f"/account/monitors/{made}")
    assert left() == [
        ("uptime.create", f"{acme.team}/shop", "Front, https://acme.example"),
        ("uptime.delete", f"{acme.team}/shop", "Front"),
    ]


def test_storage(acme, providers):  # noqa: F811
    bucket = acme.call("POST", "/storage/buckets", {"name": "assets", "project": "shop"})["name"]
    acme.call("DELETE", f"/storage/buckets/{bucket}")
    assert left() == [
        ("storage.create", f"{acme.team}/shop", "assets"), ("storage.delete", f"{acme.team}/shop", "assets"),
    ]


def test_ai_keys(acme, providers):  # noqa: F811
    key = acme.call("POST", "/ai/keys", {"label": "bot", "limit": 5, "project": "shop"})
    acme.call("PATCH", f"/ai/keys/{key['hash']}", {"limit": 10, "disabled": True})
    acme.call("PATCH", f"/ai/keys/{key['hash']}", {"disabled": False})
    acme.call("DELETE", f"/ai/keys/{key['hash']}")
    here = f"{acme.team}/shop"
    assert left() == [
        ("ai.create", here, "bot, $5 a month"), ("ai.limit", here, "bot, $10 a month"), ("ai.pause", here, "bot"),
        ("ai.resume", here, "bot"), ("ai.revoke", here, "bot"),
    ]
    assert key["key"] not in str(events())


def test_a_refused_change_leaves_nothing(acme, providers):  # noqa: F811
    providers.down = True
    for path, body in (("/storage/buckets", {"name": "assets"}), ("/ai/keys", {"label": "bot", "limit": 5})):
        answer = acme.client.post(API + path, headers=acme.people.owner, json=body)
        assert answer.status_code == 502
    assert left() == []


def test_plans_and_services_at_cloudflare(acme, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "enable_provider_actions", True)
    monkeypatch.setattr(settings, "cloudflare_api_token", "cf")
    monkeypatch.setattr(settings, "reseller_cloudflare_billing_enabled", True)

    async def zones(self, refresh=False):
        return [CloudflareZone(id="z1", name="acme.example", status="active")]

    async def answer(self, *args, **kwargs):
        return {"id": "s1", "state": "Paid"}

    monkeypatch.setattr(CloudflareClient, "list_zones", zones)
    for name in ("get_zone_subscription", "set_zone_subscription", "set_argo_smart_routing"):
        monkeypatch.setattr(CloudflareClient, name, answer)
    acme.call("POST", "/cloudflare/zones/z1/subscription", {"rate_plan_id": "pro"})
    acme.call("POST", "/cloudflare/zones/z1/services/argo/activate")
    assert left() == [("cloudflare.plan", "acme.example", "pro"), ("cloudflare.service", "acme.example", "argo")]


def test_servers(acme, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "enable_provider_actions", True)
    monkeypatch.setattr(settings, "hetzner_api_token", "h")
    raw = {"id": 42, "name": "worker-1", "server_type": {"name": "cx23"}}

    async def create(self, **wanted):
        return {"server": raw, "root_password": "pw-once"}

    async def servers(self):
        return [HetznerServer(id=42, name="worker-1", status="running", server_type="cx23")]

    async def delete(self, server_id):
        return {}

    monkeypatch.setattr(HetznerClient, "create_server", create)
    monkeypatch.setattr(HetznerClient, "list_servers", servers)
    monkeypatch.setattr(HetznerClient, "delete_server", delete)
    acme.call("POST", "/infra/servers", {"name": "worker-1"}, acme.people.platform)
    acme.call("DELETE", "/infra/servers/42", who=acme.people.platform)
    assert left() == [("server.create", "worker-1", "cx23, docker"), ("server.delete", "worker-1", "42")]
    assert "pw-once" not in str(events())


def test_prices_and_mail_relays(acme, monkeypatch):
    monkeypatch.setattr(get_settings(), "enable_provider_actions", True)

    async def relay(self, *args, **kwargs):
        return 7

    monkeypatch.setattr(MailcowClient, "create_relayhost", relay)
    price = {"wholesale_cost_cents": 2000, "rule": "markup_percent", "rule_value": 30.0}
    acme.call("PUT", "/billing/pricing/cf.plan_pro", price, acme.people.platform)
    host = {"hostname": "[smtp.relay.example]:587", "username": "me", "password": "very-secret"}
    acme.call("POST", "/mail/relayhosts", host, acme.people.platform)
    assert left() == [
        ("price.change", "cf.plan_pro", "markup_percent 30"), ("mail.relay_add", "[smtp.relay.example]:587", ""),
    ]


def test_signing_up(client):
    body = {"email": "new@lake.example", "password": "a-long-password", "org_name": "Lake"}
    assert client.post(f"{API}/auth/signup", json=body).status_code == 200
    assert events() == [("new@lake.example", "account.create", "lake", "Lake")]


@pytest.mark.parametrize("way", ["old page", "api"])
def test_accounts(client, way):
    """What a platform admin does to an account is in that account's own log."""
    people = seed_people(client)
    boss = os.environ["ADMIN_BOOTSTRAP_EMAIL"]
    lake = {"name": "Lake", "slug": "lake"}
    person = {
        "tenant_slug": "lake", "email": "lee@lake.example", "full_name": "Lee", "password": "a-long-password",
    }
    zone = {
        "tenant_slug": "lake", "provider": "cloudflare", "resource_type": "dns_zone", "external_id": "z9",
        "display_name": "lake.example",
    }

    def token(path: str) -> str:
        return re.search(r'name="csrf_token" value="([^"]+)"', client.get(path).text)[1]

    def post(path: str, body: dict | None = None):
        if way == "api":
            return client.post(API + path, headers=people.platform, json=body).raise_for_status()
        path = {"/tenant-admins": "/admins", "/tenant-resources": "/resources"}.get(path, path)
        answer = client.post(f"/admin{path}", data={**(body or {}), "csrf_token": token("/admin")}, follow_redirects=False)
        assert "success" in answer.headers["location"], answer.headers["location"]

    if way == "old page":
        client.post("/auth/login", data={
            "email": boss, "password": os.environ["ADMIN_BOOTSTRAP_PASSWORD"], "csrf_token": token("/auth/login"),
        })
    before = len(events())
    post("/tenants", lake)
    post("/tenants/lake/deactivate")
    post("/tenants/lake/activate")
    post("/tenant-admins", person)
    post("/tenant-resources", zone)
    assert events()[before:] == [
        (boss, "tenant.create", "lake", "Lake"),
        (boss, "tenant.deactivate", "lake", ""),
        (boss, "tenant.activate", "lake", ""),
        (boss, "tenant.admin_add", "lee@lake.example", "owner"),
        (boss, "tenant.resource_add", "lake.example", "cloudflare dns_zone"),
    ]
    lee = sign_in(client, person["email"], person["password"])
    seen = client.get(f"{API}/console/activity", headers=lee).json()["events"]
    assert [e["action"] for e in seen][1:] == [
        "tenant.resource_add", "tenant.admin_add", "tenant.activate", "tenant.deactivate", "tenant.create",
    ]


def test_another_plan_and_credit_are_in_the_accounts_own_log(acme):
    boss = acme.people.platform
    plan = acme.call("GET", "/plans", who=boss)[0]["key"]
    acme.call("PUT", "/tenants/acme/plan", {"plan_key": plan, "even_if_over": True}, boss)
    acme.call("POST", "/billing/credits", {"tenant_id": acme.team, "amount_usd": 10}, boss)
    seen = acme.call("GET", "/console/activity")["events"]
    assert [(e["action"], e["target"]) for e in seen] == [("credit.add", "acme"), ("tenant.plan", "acme")]


def test_taking_a_resource_back_on_the_old_page(client, acme):
    def token(path: str) -> str:
        return re.search(r'name="csrf_token" value="([^"]+)"', client.get(path).text)[1]

    client.post("/auth/login", data={
        "email": os.environ["ADMIN_BOOTSTRAP_EMAIL"], "password": os.environ["ADMIN_BOOTSTRAP_PASSWORD"],
        "csrf_token": token("/auth/login"),
    })
    page = client.get("/admin").text
    path = re.search(r'action="(/admin/resources/[^"]+/delete)"', page)[1]
    client.post(path, data={"csrf_token": token("/admin")})
    assert left()[-1] == ("tenant.resource_remove", "acme.example", "cloudflare dns_zone")


def test_a_plugin_that_the_platform_switches_for_a_team_is_in_the_teams_log(client, acme):
    async def switch():
        from sqlalchemy import select

        from app.models import AdminUser

        async with session_scope() as session:
            boss = await session.scalar(select(AdminUser).where(AdminUser.email == os.environ["ADMIN_BOOTSTRAP_EMAIL"]))
            await PluginStateService(session, get_settings()).switch(
                "uptime", enabled=False, tenant_id=acme.team, actor=boss
            )

    asyncio.run(switch())
    seen = acme.call("GET", "/console/activity")["events"]
    assert [(e["action"], e["target"]) for e in seen] == [("plugin.switch_off", "acme/uptime")]
