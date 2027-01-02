"""Thin httpx client over the Tetra Host /api/v1 contract.

A ``transport`` can be injected (e.g. ``httpx.ASGITransport(app=...)``) so the
CLI can be tested in-process against the FastAPI app without a live server.
"""

import json
import unicodedata
from collections.abc import Iterator, Sequence
from typing import Any
from urllib.parse import quote, urlencode

import httpx


class TetraError(Exception):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


# How long a build log may be quiet. The panel says something every 15 seconds, an older one only
# when there is news.
_LOG_READ_TIMEOUT = 300.0


def _plain(text: str) -> str:
    """Without capitals and accents, so that "Résumé" is found by "resume"."""
    return "".join(ch for ch in unicodedata.normalize("NFD", text) if not unicodedata.combining(ch)).lower()


class TetraClient:
    def __init__(
        self,
        base_url: str,
        token: str = "",
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.base = base_url.rstrip("/")
        self.api = f"{self.base}/api/v1"
        self.token = token
        self._transport = transport
        self._timeout = timeout

    def _client(self) -> httpx.Client:
        return httpx.Client(transport=self._transport, timeout=self._timeout)

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _request(self, method: str, path: str, *, json_body: Any = None, params: dict | None = None) -> Any:
        with self._client() as client:
            response = client.request(
                method, f"{self.api}{path}", headers=self._headers(), json=json_body, params=params
            )
        if response.status_code == 204:
            return None
        if response.is_redirect:
            raise self._moved(response)
        if response.status_code >= 400:
            detail: Any = response.text
            try:
                answer = response.json()
                detail = answer.get("detail", detail)
                if isinstance(detail, list):
                    detail = "; ".join(f"{wrong['loc'][-1]}: {wrong['msg']}" for wrong in detail)
                # A refused move names the variables in the way.
                if isinstance(answer.get("variables"), list) and answer["variables"]:
                    detail = f"{detail} {', '.join(map(str, answer['variables']))}"
            except (ValueError, AttributeError, LookupError, TypeError):
                pass  # Not in the form the panel gives its reasons in: said as it came.
            raise TetraError(str(detail), response.status_code)
        try:
            return response.json()
        except ValueError:
            return response.text

    def _moved(self, response: httpx.Response) -> TetraError:
        """Not followed: it can lead to another host, and the password or key would go along."""
        to, api, _ = str(response.url.join(response.headers.get("Location", ""))).partition("/api/v1/")
        text = f"{self.base} isn't the panel's address. Check it."
        if api and to != self.base:
            text = f"{self.base} leads to {to} now. Sign in there: tetra login --url {to}"
        return TetraError(text, response.status_code)

    # ── Auth ──────────────────────────────────────────────────────────────
    def login(self, email: str, password: str, code: str | None = None) -> str:
        body: dict[str, Any] = {"email": email, "password": password}
        if code:
            body["code"] = code
        data = self._request("POST", "/auth/login", json_body=body)
        self.token = data["token"]
        return self.token

    def me(self) -> Any:
        return self._request("GET", "/auth/me")

    # ── Reseller (Cloudflare plans + services) ─────────────────────────────
    def cf_services(self) -> Any:
        return self._request("GET", "/cloudflare/services")

    def cf_zones(self) -> Any:
        return self._request("GET", "/cloudflare/zones")

    def cf_zone_plans(self, zone_id: str) -> Any:
        return self._request("GET", f"/cloudflare/zones/{zone_id}/plans")

    def cf_zone_subscription(self, zone_id: str) -> Any:
        return self._request("GET", f"/cloudflare/zones/{zone_id}/subscription")

    def cf_activate_plan(self, zone_id: str, rate_plan_id: str, frequency: str = "monthly") -> Any:
        return self._request(
            "POST", f"/cloudflare/zones/{zone_id}/subscription",
            json_body={"rate_plan_id": rate_plan_id, "frequency": frequency},
        )

    def cf_activate_service(self, zone_id: str, service_key: str) -> Any:
        return self._request(
            "POST", f"/cloudflare/zones/{zone_id}/services/{service_key}/activate"
        )

    # ── Reseller (AI models — OpenRouter runtime keys) ─────────────────────
    def ai_models(self) -> Any:
        return self._request("GET", "/ai/models")

    def ai_keys(self) -> Any:
        return self._request("GET", "/ai/keys")

    def ai_provision(
        self, label: str, limit: float | None = None, limit_reset: str = "monthly", project: str = ""
    ) -> Any:
        body: dict = {"label": label, "limit_reset": limit_reset}
        if limit is not None:
            body["limit"] = limit
        if project:
            body["project"] = project
        return self._request("POST", "/ai/keys", json_body=body)

    def ai_move(self, key_hash: str, project: str) -> Any:
        """Puts a key of no project into ``project``."""
        return self._request(
            "POST", f"/console/projects/{quote(project, safe='')}/ai-access/{quote(key_hash, safe='')}/move"
        )

    def ai_update(self, key_hash: str, limit: float | None = None, disabled: bool | None = None) -> Any:
        body: dict = {}
        if limit is not None:
            body["limit"] = limit
        if disabled is not None:
            body["disabled"] = disabled
        return self._request("PATCH", f"/ai/keys/{key_hash}", json_body=body)

    def ai_revoke(self, key_hash: str) -> Any:
        return self._request("DELETE", f"/ai/keys/{key_hash}")

    def ai_status(self) -> Any:
        return self._request("GET", "/ai/status")

    def ai_chat(self, model: str, prompt: str) -> Any:
        body = {"model": model, "messages": [{"role": "user", "content": prompt}]}
        return self._request("POST", "/ai/chat", json_body=body)

    def ai_usage(self, days: int = 30) -> Any:
        return self._request("GET", "/ai/usage", params={"days": days})

    def credits_balance(self) -> Any:
        return self._request("GET", "/billing/credits")

    def credits_topup(self, tenant_id: str, amount_usd: float) -> Any:
        return self._request(
            "POST", "/billing/credits", json_body={"tenant_id": tenant_id, "amount_usd": amount_usd}
        )

    # ── Object storage (R2 buckets) ────────────────────────────────────────
    def storage_status(self) -> Any:
        return self._request("GET", "/storage/status")

    def storage_buckets(self) -> Any:
        return self._request("GET", "/storage/buckets")

    def storage_create(self, name: str, project: str = "") -> Any:
        body: dict = {"name": name}
        if project:
            body["project"] = project
        return self._request("POST", "/storage/buckets", json_body=body)

    def storage_move(self, name: str, project: str) -> Any:
        """Puts a bucket of no project into ``project``."""
        return self._request(
            "POST", f"/console/projects/{quote(project, safe='')}/storage/{quote(name, safe='')}/move"
        )

    def storage_delete(self, name: str) -> Any:
        return self._request("DELETE", f"/storage/buckets/{name}")

    # ── Scheduled jobs ─────────────────────────────────────────────────────
    def jobs_list(self) -> Any:
        return self._request("GET", "/jobs")

    def jobs_create(
        self, name: str, cron: str, url: str, method: str = "GET", project: str = ""
    ) -> Any:
        body = {"name": name, "cron": cron, "url": url, "method": method}
        if project:
            body["project"] = project
        return self._request("POST", "/jobs", json_body=body)

    def jobs_move(self, job_id: str, project: str) -> Any:
        """Puts a job of no project into ``project``."""
        return self._request(
            "POST", f"/console/projects/{quote(project, safe='')}/cron-jobs/{job_id}/move"
        )

    def jobs_delete(self, job_id: str) -> Any:
        return self._request("DELETE", f"/jobs/{job_id}")

    # ── Plugins ────────────────────────────────────────────────────────────
    def plugins(self, *, platform: bool = False) -> Any:
        return self._request("GET", "/admin/plugins" if platform else "/plugins")

    def switch_plugin(
        self, key: str, enabled: bool, *, together: Sequence[str] = (), platform: bool = False
    ) -> Any:
        """``together``: plugins that can't work without this one and go off with it."""
        return self._request(
            "PUT", f"{'/admin' if platform else ''}/plugins/{key}",
            json_body={"enabled": enabled, "with": list(together)},
        )

    def plugin_settings(self, key: str) -> Any:
        return self._request("GET", f"/plugins/{key}/settings")

    def change_plugin_settings(self, key: str, changes: dict[str, str]) -> Any:
        return self._request("PATCH", f"/plugins/{key}/settings", json_body=changes)

    # ── Team / RBAC ────────────────────────────────────────────────────────
    def team(self) -> Any:
        return self._request("GET", "/team")

    def team_invite(self, email: str, role: str = "member") -> Any:
        return self._request("POST", "/team/invites", json_body={"email": email, "role": role})

    def team_revoke(self, invite_id: str) -> Any:
        return self._request("DELETE", f"/team/invites/{invite_id}")

    def team_role(self, member_id: str, role: str) -> Any:
        return self._request("POST", f"/team/members/{member_id}/role", json_body={"role": role})

    def team_remove(self, member_id: str) -> Any:
        return self._request("DELETE", f"/team/members/{member_id}")

    def team_disconnect_ai(self, member_id: str) -> Any:
        return self._request("DELETE", f"/team/members/{member_id}/ai-apps")

    def team_activity(self, *, limit: int = 50, before: str = "", project: str = "") -> Any:
        params: dict[str, Any] = {"limit": limit}
        if project:
            params["project"] = project
        if before:
            params["before"] = before
        return self._request("GET", "/console/activity", params=params)

    def team_rename(self, name: str) -> Any:
        return self._request("PATCH", "/console/team", json_body={"name": name})

    # ── Single sign-on (OIDC) ──────────────────────────────────────────────
    def sso_get(self) -> Any:
        return self._request("GET", "/sso")

    def sso_set(self, body: dict[str, Any]) -> Any:
        return self._request("PUT", "/sso", json_body=body)

    def sso_delete(self) -> Any:
        return self._request("DELETE", "/sso")

    # ── Reseller billing (pricing + ledger) ────────────────────────────────
    def billing_pricing(self) -> Any:
        return self._request("GET", "/billing/pricing")

    def billing_set_price(
        self, offering_key: str, *, provider: str = "", cost_shape: str = "recurring",
        wholesale_cost_cents: int = 0, unit: str = "", rule: str = "markup_percent",
        rule_value: float = 0.0,
    ) -> Any:
        return self._request(
            "PUT", f"/billing/pricing/{offering_key}",
            json_body={
                "provider": provider, "cost_shape": cost_shape,
                "wholesale_cost_cents": wholesale_cost_cents, "unit": unit,
                "rule": rule, "rule_value": rule_value,
            },
        )

    def billing_quote(self, offering_key: str, wholesale_cents: int | None = None) -> Any:
        params = {"wholesale_cents": str(wholesale_cents)} if wholesale_cents is not None else None
        return self._request("GET", f"/billing/quote/{offering_key}", params=params)

    def billing_charges(self) -> Any:
        return self._request("GET", "/billing/charges")

    def audit(
        self, *, limit: int = 50, offset: int = 0, action: str = "", actor: str = "", account: str = ""
    ) -> Any:
        params = {"limit": str(limit), "offset": str(offset)}
        if action:
            params["action"] = action
        if actor:
            params["actor"] = actor
        if account:
            params["account"] = account
        return self._request("GET", "/audit", params=params)

    def account_update(self, full_name: str, email: str, current_password: str = "") -> Any:
        """Another email needs the current password."""
        body = {"full_name": full_name, "email": email}
        if current_password:
            body["current_password"] = current_password
        return self._request("PATCH", "/account", json_body=body)

    def account_photo(self, photo: str) -> Any:
        """``photo`` is a data: address, or empty to remove it."""
        return self._request("PUT", "/account/photo", json_body={"photo": photo})

    def account_password(self, current_password: str, new_password: str) -> Any:
        return self._request(
            "POST", "/account/password",
            json_body={"current_password": current_password, "new_password": new_password},
        )

    def dashboard(self) -> Any:
        return self._request("GET", "/dashboard")

    # ── Engine app observability ──────────────────────────────────────────
    def app_analytics(self, project: str, period: str = "7d") -> Any:
        return self._request("GET", f"/apps/{project}/analytics", params={"period": period})

    def app_at_cloudflare(self, project: str, period: str = "7d") -> Any:
        return self._request("GET", f"/apps/{project}/analytics/cloudflare", params={"period": period})

    def analytics(self, period: str = "7d") -> Any:
        return self._request("GET", "/console/analytics", params={"period": period})

    def analytics_report(self, *, app: str = "", project: str = "", period: str = "7d", as_csv: bool = False) -> Any:
        """Of all apps, of a project's, or of one. As CSV it is text."""
        asked = {"period": period, "project": project, "app": app}
        return self._request(
            "GET", f"/console/analytics/report{'.csv' if as_csv else ''}", params={k: v for k, v in asked.items() if v}
        )

    def security(self) -> Any:
        """What to put right in all projects."""
        return self._request("GET", "/console/security")

    def attacks_if_watched(self, period: str) -> Any:
        """None when the plugin that watches is switched off."""
        try:
            return self.attacks_summary(period=period)
        except TetraError as exc:
            if exc.status == 404:
                return None
            raise

    def attacks_summary(self, *, project: str = "", period: str = "7d") -> Any:
        asked = {"period": period, "project": project}
        return self._request("GET", "/console/security/attacks/summary", params={k: v for k, v in asked.items() if v})

    def attacks(self, *, project: str = "", period: str = "7d", search: str = "", page: int = 1) -> Any:
        asked = {"period": period, "project": project, "search": search, "page": page}
        return self._request("GET", "/console/security/attacks", params={k: v for k, v in asked.items() if v})

    def attacks_from(self, address: str) -> Any:
        return self._request("GET", f"/console/security/attacks/from/{quote(address, safe='')}")

    def attack_watch(self) -> Any:
        return self._request("GET", "/admin/security")

    def set_attack_watch(self, wanted: bool) -> Any:
        return self._request("PUT", "/admin/security", json_body={"wanted": wanted})

    def app_errors(self, project: str) -> Any:
        return self._request("GET", f"/apps/{project}/errors")

    # ── DNS ───────────────────────────────────────────────────────────────
    def dns(self, zone: str | None = None, *, refresh: bool = False) -> Any:
        params = {**({"zone": zone} if zone else {}), **({"refresh": "1"} if refresh else {})}
        return self._request("GET", "/dns", params=params or None)

    def dns_add(
        self, zone_id: str, record_type: str, name: str, content: str, ttl: int = 1, proxied: bool = False,
        priority: int | None = None,
    ) -> Any:
        body = {"type": record_type, "name": name, "content": content, "ttl": ttl, "proxied": proxied}
        if priority is not None:
            body["priority"] = priority
        return self._request("POST", f"/dns/zones/{zone_id}/records", json_body=body)

    def dns_update(
        self,
        zone_id: str,
        record_id: str,
        record_type: str,
        name: str,
        content: str,
        ttl: int = 1,
        proxied: bool = False,
        priority: int | None = None,
        was: dict[str, Any] | None = None,
    ) -> Any:
        """With ``was``, the record as you read it, one that changed meanwhile is refused (409)."""
        body: dict[str, Any] = {
            "type": record_type,
            "name": name,
            "content": content,
            "ttl": ttl,
            "proxied": proxied,
        }
        if priority is not None:
            body["priority"] = priority
        if was is not None:
            body["was"] = was
        return self._request("PUT", f"/dns/zones/{zone_id}/records/{record_id}", json_body=body)

    def dns_rm(self, zone_id: str, record_id: str) -> Any:
        return self._request("DELETE", f"/dns/zones/{zone_id}/records/{record_id}")

    # ── Zone tools ────────────────────────────────────────────────────────
    def zone_settings(self, zone_id: str) -> Any:
        return self._request("GET", f"/dns/zones/{zone_id}/settings")

    def zone_set(self, zone_id: str, setting: str, value: str) -> Any:
        return self._request(
            "PATCH", f"/dns/zones/{zone_id}/settings", json_body={"setting": setting, "value": value}
        )

    def zone_dnssec(self, zone_id: str, status: str) -> Any:
        return self._request("PATCH", f"/dns/zones/{zone_id}/dnssec", json_body={"status": status})

    def zone_purge(self, zone_id: str, everything: bool = True, files: list[str] | None = None) -> Any:
        return self._request(
            "POST", f"/dns/zones/{zone_id}/purge", json_body={"everything": everything, "files": files or []}
        )

    def zone_analytics(self, zone_id: str, days: int = 7) -> Any:
        return self._request("GET", f"/dns/zones/{zone_id}/analytics", params={"days": days})

    def dns_export(self, zone_id: str) -> Any:
        return self._request("GET", f"/dns/zones/{zone_id}/export")

    def dns_import(self, zone_id: str, bind: str) -> Any:
        return self._request("POST", f"/dns/zones/{zone_id}/import", json_body={"bind": bind})

    # ── Env vars ──────────────────────────────────────────────────────────

    # ── Apps (Tetra Engine — pre-defined Docker containers) ───────────────
    def apps_catalog(self, search: str | None = None, category: str | None = None) -> Any:
        params: dict[str, str] = {}
        if search:
            params["search"] = search
        if category:
            params["category"] = category
        return self._request("GET", "/apps/catalog", params=params or None)

    def marketplace(self, words: str = "", category: str = "") -> Any:
        """The apps that hold every word, those with the words in their name first, as the console finds them."""
        found = self._request("GET", "/marketplace")
        categories = {_plain(name): name for name in found["categories"]}
        if category and _plain(category) not in categories:
            raise TetraError(f"There is no category {category}. Choose from: {', '.join(found['categories'])}.", 404)
        wanted = _plain(words).split()

        def holds(*texts: str) -> bool:
            return all(word in _plain(" ".join(texts)) for word in wanted)

        apps = [
            app for app in found["apps"]
            if (not category or app["category"] == categories[_plain(category)])
            and holds(app["name"], app["description"], app["category"], *app["tags"])
        ]
        if wanted:
            apps.sort(key=lambda app: not holds(app["name"]))
        return found | {"apps": apps}

    def marketplace_app(self, app_id: str) -> Any:
        return self._request("GET", f"/marketplace/{quote(app_id, safe='')}")

    def marketplace_popular(self) -> Any:
        return self._request("GET", "/marketplace/popular")

    def marketplace_hide(self, repo: str, hidden: bool) -> Any:
        return self._request("PUT", "/marketplace/popular/hidden", json_body={"repo": repo, "hidden": hidden})

    def apps(self) -> Any:
        return self._request("GET", "/apps")

    def apps_install(
        self,
        slug: str,
        name: str | None = None,
        domain: str | None = None,
        environment_id: str | None = None,
        new_project: str | None = None,
        wait: bool = True,
    ) -> Any:
        """Without ``wait`` it answers once it has begun, with the ``deployment_id`` to follow."""
        body: dict[str, Any] = {"slug": slug}
        if not wait:
            body["wait"] = False
        if new_project:
            body["new_project"] = new_project
        if name:
            body["name"] = name
        if domain:
            body["domain"] = domain
        if environment_id:
            body["environment_id"] = environment_id
        return self._request("POST", "/apps/install", json_body=body)

    def apps_start(self, project: str) -> Any:
        return self._request("POST", f"/apps/{project}/start")

    def apps_stop(self, project: str) -> Any:
        return self._request("POST", f"/apps/{project}/stop")

    def apps_restart(self, project: str) -> Any:
        return self._request("POST", f"/apps/{project}/restart")

    def apps_volumes(self, project: str) -> Any:
        return self._request("GET", f"/apps/{project}/volumes")

    def app_volume_add(self, project: str, name: str, path: str) -> Any:
        return self._request("POST", f"/apps/{project}/volumes", json_body={"name": name, "path": path})

    def app_volume_change(self, project: str, name: str, **changes: Any) -> Any:
        """``path``, or ``attached``: whether the app has it from the next deploy on."""
        return self._request("PATCH", f"/apps/{project}/volumes/{name}", json_body=changes)

    def app_volume_delete(self, project: str, name: str) -> Any:
        return self._request("DELETE", f"/apps/{project}/volumes/{name}", params={"confirm": name})

    def apps_rm(self, project: str, volumes: bool = False) -> Any:
        return self._request("DELETE", f"/apps/{project}", params={"volumes": "1"} if volumes else None)

    def apps_logs(
        self, project: str, *, lines: int | None = None, period: str | None = None, times: bool = False
    ) -> Any:
        asked = {"lines": lines, "period": period, "times": times or None}
        return self._request(
            "GET", f"/apps/{project}/logs", params={k: v for k, v in asked.items() if v is not None}
        )

    # ── Managed databases ─────────────────────────────────────────
    def db_engines(self) -> Any:
        return self._request("GET", "/databases/engines")

    def databases(self) -> Any:
        return self._request("GET", "/databases")

    def db_create(
        self,
        name: str,
        engine: str,
        version: str | None = None,
        environment_id: str | None = None,
    ) -> Any:
        body: dict[str, Any] = {"name": name, "engine": engine}
        if version:
            body["version"] = version
        if environment_id:
            body["environment_id"] = environment_id
        return self._request("POST", "/databases", json_body=body)

    def db_schedule(
        self, environment_id: str, *, time: str | None = None, days: int | None = None
    ) -> Any:
        """One backup schedule for the databases of an environment. Leaves out what isn't given."""
        body = {k: v for k, v in (("time", time), ("days", days)) if v is not None}
        params = {"environment_id": environment_id}
        if not body:
            return self._request("GET", "/databases/schedule", params=params)
        return self._request("PATCH", "/databases/schedule", json_body=body, params=params)

    # ── Backups of apps ──

    def backups(self, environment_id: str) -> Any:
        """An environment's apps, what each has to back up, its last backup, and the schedule."""
        return self._request("GET", "/backups", params={"environment_id": environment_id})

    def backup_history(self, environment_id: str, item: str = "") -> Any:
        params = {"environment_id": environment_id, **({"item": item} if item else {})}
        return self._request("GET", "/backups/history", params=params)

    def back_up_now(self, environment_id: str, days_away: int | None = None) -> Any:
        body = {} if days_away is None else {"days_away": days_away}
        params = {"environment_id": environment_id}
        return self._request("POST", "/backups", json_body=body, params=params)

    def backup_plan(self, environment_id: str, plan: dict[str, Any]) -> Any:
        params = {"environment_id": environment_id}
        return self._request("PUT", "/backups/plan", json_body=plan, params=params)

    def backup_restore(self, backup_id: str, confirm: str) -> Any:
        return self._request(
            "POST", f"/backups/{quote(backup_id, safe='')}/restore", json_body={"confirm": confirm}
        )

    def backup_status(self) -> Any:
        """Every team's backups and the panel's own, for platform admins."""
        return self._request("GET", "/admin/backups")

    def back_up_mail(self) -> Any:
        """The whole mail server, for platform admins."""
        return self._request("POST", "/admin/backups/mail")

    def mail_backup_schedule(self, every_hours: int) -> Any:
        return self._request("PUT", "/admin/backups/mail", json_body={"every_hours": every_hours})

    def db_get(self, database_id: str) -> Any:
        return self._request("GET", f"/databases/{database_id}")

    def db_update(self, database_id: str, *, cron: str | None = None, keep: int | None = None) -> Any:
        body: dict[str, Any] = {}
        if cron is not None:
            body["backup_cron"] = cron
        if keep is not None:
            body["backup_keep"] = keep
        return self._request("PATCH", f"/databases/{database_id}", json_body=body)

    def db_rm(self, database_id: str) -> Any:
        return self._request("DELETE", f"/databases/{database_id}")

    def db_control(self, database_id: str, action: str) -> Any:
        return self._request("POST", f"/databases/{database_id}/{action}")

    def db_connection(self, database_id: str) -> Any:
        return self._request("GET", f"/databases/{database_id}/connection")

    def db_link(self, database_id: str, project: str, key: str = "DATABASE_URL") -> Any:
        return self._request(
            "POST", f"/databases/{database_id}/link", json_body={"project": project, "key": key}
        )

    def db_backups(self, database_id: str) -> Any:
        return self._request("GET", f"/databases/{database_id}/backups")

    def db_backup(self, database_id: str) -> Any:
        return self._request("POST", f"/databases/{database_id}/backups")

    def db_restore(self, database_id: str, backup_id: str) -> Any:
        return self._request("POST", f"/databases/{database_id}/backups/{backup_id}/restore")

    def db_backup_rm(self, database_id: str, backup_id: str) -> Any:
        return self._request("DELETE", f"/databases/{database_id}/backups/{backup_id}")

    def apps_compute(self, project: str) -> Any:
        return self._request("GET", f"/apps/{project}/compute")

    # ── Deploys (build & run git repos) ───────────────────────────────────
    def deploy_git(
        self,
        git_url: str,
        name: str,
        ref: str = "main",
        port: int = 3000,
        environment_id: str | None = None,
    ) -> Any:
        body: dict[str, Any] = {"git_url": git_url, "ref": ref, "name": name, "port": port}
        if environment_id:
            body["environment_id"] = environment_id
        return self._request("POST", "/deploys/git", json_body=body)

    def native_deploys(self, project: str | None = None, limit: int = 20) -> Any:
        query: dict[str, Any] = {"limit": limit}
        if project:
            query["project"] = project
        return self._request("GET", f"/deploys?{urlencode(query)}")

    def redeploy(self, project: str, commit: str = "") -> Any:
        """Deploy an app from Git again: the newest of its branch, or an earlier commit."""
        return self._request("POST", f"/deploys/{project}/redeploy", json_body={"commit": commit})

    def app_settings(self, project: str) -> Any:
        return self._request("GET", f"/deploys/{project}/settings")

    def app_settings_update(self, project: str, changes: dict[str, Any]) -> Any:
        return self._request("PATCH", f"/deploys/{project}/settings", json_body=changes)

    def repository_key(self, repository: str) -> Any:
        """The public half of the team's deploy key for a repository."""
        return self._request("GET", f"/repositories/key?{urlencode({'repository': repository})}")

    def make_repository_key(self, repository: str) -> Any:
        return self._request("POST", "/repositories/key", json_body={"repository": repository})

    def remove_repository_key(self, repository: str) -> Any:
        return self._request("DELETE", f"/repositories/key?{urlencode({'repository': repository})}")

    def check_repository(self, repository: str) -> Any:
        """Whether the team's deploys can read it now."""
        return self._request("POST", "/repositories/check", json_body={"repository": repository})

    def accept_git_host(self, repository: str, fingerprint: str) -> Any:
        return self._request(
            "POST", "/repositories/host", json_body={"repository": repository, "fingerprint": fingerprint}
        )

    def explain_deployment(self, deployment_id: str) -> Any:
        return self._request("GET", f"/deploys/{deployment_id}/explain")

    def explain_error(self, project: str, issue_id: str) -> Any:
        return self._request("GET", f"/apps/{project}/errors/{issue_id}/explain")

    def list_tokens(self) -> Any:
        return self._request("GET", "/account/tokens")

    def create_token(
        self, name: str, *, read_only: bool = False, expires_in_days: int | None = None
    ) -> Any:
        body: dict[str, Any] = {"name": name}
        if read_only:
            body["read_only"] = True
        if expires_in_days:
            body["expires_in_days"] = expires_in_days
        return self._request("POST", "/account/tokens", json_body=body)

    def revoke_token(self, token_id: str) -> Any:
        return self._request("DELETE", f"/account/tokens/{token_id}")

    # --- AI apps: keys that only open the panel's /mcp ---
    def ai_apps(self) -> Any:
        return self._request("GET", "/console/ai-apps")

    def ai_app_connect(self, name: str, *, changes: bool = False, days: int = 90) -> Any:
        body = {"name": name, "changes": changes, "days": days}
        return self._request("POST", "/console/ai-apps", json_body=body)

    def ai_app_disconnect(self, key_id: str) -> Any:
        return self._request("DELETE", f"/console/ai-apps/{key_id}")

    # --- Two-factor auth ---
    def two_factor_status(self) -> Any:
        return self._request("GET", "/account/2fa")

    def two_factor_setup(self) -> Any:
        return self._request("POST", "/account/2fa/setup")

    def two_factor_enable(self, code: str) -> Any:
        return self._request("POST", "/account/2fa/enable", json_body={"code": code})

    def two_factor_disable(self, password: str) -> Any:
        return self._request("POST", "/account/2fa/disable", json_body={"password": password})

    # --- Notification channels (outbound webhooks) ---
    def list_notifications(self) -> Any:
        return self._request("GET", "/account/notifications")

    def create_notification(self, name: str, url: str, events: str = "*") -> Any:
        return self._request(
            "POST", "/account/notifications", json_body={"name": name, "url": url, "events": events}
        )

    def delete_notification(self, channel_id: str) -> Any:
        return self._request("DELETE", f"/account/notifications/{channel_id}")

    def test_notification(self, channel_id: str) -> Any:
        return self._request("POST", f"/account/notifications/{channel_id}/test")

    # --- Uptime monitors ---
    def list_monitors(self) -> Any:
        return self._request("GET", "/account/monitors")

    def create_monitor(self, name: str, url: str, project: str = "") -> Any:
        body = {"name": name, "url": url}
        if project:
            body["project"] = project
        return self._request("POST", "/account/monitors", json_body=body)

    def move_monitor(self, monitor_id: str, project: str) -> Any:
        """Puts a monitor of no project into ``project``."""
        return self._request(
            "POST", f"/console/projects/{quote(project, safe='')}/uptime/{monitor_id}/move"
        )

    def delete_monitor(self, monitor_id: str) -> Any:
        return self._request("DELETE", f"/account/monitors/{monitor_id}")

    def check_monitor(self, monitor_id: str) -> Any:
        return self._request("POST", f"/account/monitors/{monitor_id}/check")

    def deploy_status(self, deployment_id: str) -> Any:
        return self._request("GET", f"/deploys/{deployment_id}")

    def rollback_deploy(self, deployment_id: str) -> Any:
        return self._request("POST", f"/deploys/{deployment_id}/rollback")

    def cancel_deploy(self, deployment_id: str) -> Any:
        return self._request("POST", f"/deploys/{deployment_id}/cancel")

    def stream_deploy_logs(self, deployment_id: str) -> Iterator[tuple[str, dict]]:
        """Yield (event, data) tuples from a native deploy's SSE build-log stream."""
        url = f"{self.api}/deploys/{deployment_id}/logs/stream"
        timeout = httpx.Timeout(self._timeout, read=_LOG_READ_TIMEOUT)
        with self._client() as client, client.stream(
            "GET", url, headers=self._headers(), timeout=timeout
        ) as response:
            if response.status_code >= 400:
                raise TetraError(f"log stream failed ({response.status_code})", response.status_code)
            event = "message"
            for line in response.iter_lines():
                if not line:
                    continue
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    payload = line[5:].strip()
                    try:
                        data = json.loads(payload)
                    except ValueError:
                        data = {"raw": payload}
                    yield event, data
                    event = "message"

    def deploy_env(self, project: str) -> Any:
        return self._request("GET", f"/deploys/{project}/env")

    def variables_waiting(self, project: str) -> dict[str, Any]:
        """Whether changes to an app's variables wait for a deployment. Empty when the panel is from
        before it could say."""
        try:
            answer = self._request("GET", f"/deploys/{project}/env/waiting")
        except TetraError as exc:
            if exc.status not in (404, 405):
                raise
            answer = {}
        return answer if isinstance(answer, dict) else {}

    def deploy_env_set(
        self, project: str, key: str, value: str, is_secret: bool = False, is_build_time: bool = False
    ) -> Any:
        return self._request(
            "POST", f"/deploys/{project}/env",
            json_body={"key": key, "value": value, "is_secret": is_secret, "is_build_time": is_build_time},
        )

    def deploy_env_rm(self, project: str, key: str) -> Any:
        return self._request("DELETE", f"/deploys/{project}/env/{key}")

    def deploy_references(self, project: str) -> Any:
        """Services an app's variables can reference as ``${{service.field}}``."""
        return self._request("GET", f"/deploys/{project}/references")

    def create_deploy_hook(
        self, project: str, git_url: str, ref: str = "main", port: int = 3000,
        previews: bool = True,
    ) -> Any:
        return self._request(
            "POST", "/deploy-hooks",
            json_body={
                "project": project, "git_url": git_url, "ref": ref, "port": port,
                "previews": previews,
            },
        )

    def deploy_hooks(self) -> Any:
        return self._request("GET", "/deploy-hooks")

    def delete_deploy_hook(self, hook_id: str) -> Any:
        return self._request("DELETE", f"/deploy-hooks/{hook_id}")

    # ── Preview environments ──────────────────────────────────────────────
    def previews(self, project: str | None = None) -> Any:
        return self._request("GET", "/previews", params={"project": project} if project else None)

    def delete_preview(self, preview_id: str) -> Any:
        return self._request("DELETE", f"/previews/{preview_id}")

    # ── Own infrastructure (Hetzner, platform-admin) ──────────────────────
    def infra_servers(self) -> Any:
        return self._request("GET", "/infra/servers")

    def infra_provision(
        self, name: str, server_type: str = "", image: str = "", location: str = "",
        role: str = "docker", mail_hostname: str = "",
    ) -> Any:
        return self._request(
            "POST", "/infra/servers",
            json_body={
                "name": name, "server_type": server_type, "image": image,
                "location": location, "role": role, "mail_hostname": mail_hostname,
            },
        )

    def infra_destroy(self, server_id: int) -> Any:
        return self._request("DELETE", f"/infra/servers/{server_id}")

    # ── Custom domains ────────────────────────────────────────────────────
    def domains(self, project: str | None = None) -> Any:
        return self._request("GET", "/domains", params={"project": project} if project else None)

    def console_project(self, project: str, env: str = "production") -> Any:
        """One environment of a project with its apps and databases, as the console shows it."""
        return self._request("GET", f"/console/projects/{quote(project, safe='')}", params={"env": env})

    def console_app(self, project: str, app: str, env: str = "production") -> Any:
        """One app of a project: what is live of it and the parts it is made of."""
        return self._request(
            "GET", f"/console/projects/{quote(project, safe='')}/apps/{quote(app, safe='')}", params={"env": env}
        )

    def project_map(self, project: str, env: str = "production") -> dict[str, Any]:
        """A project's services with what failed, their data and what uses what."""
        services = self.console_project(project, env)["services"]
        found = self._request("GET", f"/console/projects/{quote(project, safe='')}/map", params={"env": env})
        return {"services": services, **{key: value for key, value in found.items() if key != "places"}}

    def project_security(self, project: str) -> Any:
        """What to put right in a project, the worst first."""
        return self._request("GET", f"/console/projects/{quote(project, safe='')}/security")

    def domains_overview(self) -> Any:
        """Account-level domains joined by apex: DNS zone, mail and routed hostnames."""
        return self._request("GET", "/domains/overview")

    def domains_routing(self) -> Any:
        """Whether visitors can reach the apps on the server: ``works`` is null when unknown."""
        return self._request("GET", "/domains/routing")

    def domain_add(self, project: str, hostname: str) -> Any:
        return self._request(
            "POST", "/domains", json_body={"project": project, "hostname": hostname}
        )

    def domain_verify(self, domain_id: str) -> Any:
        return self._request("POST", f"/domains/{domain_id}/verify")

    def domain_rm(self, domain_id: str) -> Any:
        return self._request("DELETE", f"/domains/{domain_id}")

    # ── Plans ─────────────────────────────────────────────────────────────
    def plans(self, include_archived: bool = False) -> list[dict]:
        return self._request("GET", "/plans", params={"include_archived": str(include_archived).lower()})

    def plan_create(self, **fields: Any) -> Any:
        return self._request("POST", "/plans", json_body=fields)

    def plan_update(self, plan_id: int | str, **fields: Any) -> Any:
        return self._request("PATCH", f"/plans/{plan_id}", json_body=fields)

    def plan_archive(self, plan_id: int | str) -> Any:
        return self._request("POST", f"/plans/{plan_id}/archive")

    # ── Tenants ───────────────────────────────────────────────────────────
    def tenants(self) -> list[dict]:
        return self._request("GET", "/tenants")

    def tenant_action(self, slug: str, action: str) -> Any:
        return self._request("POST", f"/tenants/{slug}/{action}")

    def tenant_plan(self, slug: str, plan_key: str, *, even_if_over: bool = False) -> Any:
        return self._request(
            "PUT", f"/tenants/{slug}/plan",
            json_body={"plan_key": plan_key, "even_if_over": even_if_over},
        )

    # ── Platform admin ────────────────────────────────────────────────────
    def accounts(self) -> list[dict]:
        """Every account on the platform, with its owners."""
        return self._request("GET", "/admin/accounts")

    def account(self, slug: str) -> Any:
        return self._request("GET", f"/admin/accounts/{slug}")

    def create_account(self, name: str, owner_email: str, plan_key: str = "") -> Any:
        """The account and the link for its owner, which is answered only here."""
        return self._request(
            "POST", "/admin/accounts",
            json_body={"name": name, "owner_email": owner_email, "plan_key": plan_key},
        )

    def account_owner_link(self, slug: str, email: str) -> Any:
        return self._request("POST", f"/admin/accounts/{slug}/owner-link", json_body={"email": email})

    def panel_mail(self) -> Any:
        """How the panel's own email is set up. The password is never part of it."""
        return self._request("GET", "/admin/mail")

    def set_panel_mail(self, setup: dict[str, Any]) -> Any:
        return self._request("PUT", "/admin/mail", json_body=setup)

    def test_panel_mail(self) -> Any:
        return self._request("POST", "/admin/mail/test")

    def panel_mail_log(self) -> Any:
        return self._request("GET", "/admin/mail/messages")

    def account_cancel_link(self, slug: str, invite_id: str) -> Any:
        return self._request("DELETE", f"/admin/accounts/{slug}/invites/{invite_id}")

    def admin_overview(self) -> Any:
        return self._request("GET", "/admin/overview")

    # ── Workspaces: team → project → environment → app ───────────────────
    def teams(self) -> list[dict]:
        return self._request("GET", "/teams")

    def team_detail(self, team: str) -> Any:
        return self._request("GET", f"/teams/{team}")

    def team_projects(self, team: str) -> list[dict]:
        return self._request("GET", f"/teams/{team}/projects")

    def create_team_project(self, team: str, name: str, slug: str | None = None) -> Any:
        body: dict[str, Any] = {"name": name}
        if slug:
            body["slug"] = slug
        return self._request("POST", f"/teams/{team}/projects", json_body=body)

    def rename_team_project(self, team: str, project: str, name: str) -> Any:
        return self._request("PATCH", f"/teams/{team}/projects/{project}", json_body={"name": name})

    def delete_team_project(self, team: str, project: str) -> Any:
        return self._request("DELETE", f"/teams/{team}/projects/{project}")

    def environments(self, team: str, project: str) -> list[dict]:
        return self._request("GET", f"/teams/{team}/projects/{project}/environments")

    def create_environment(
        self, team: str, project: str, name: str, kind: str = "staging", slug: str | None = None
    ) -> Any:
        body: dict[str, Any] = {"name": name, "kind": kind}
        if slug:
            body["slug"] = slug
        return self._request("POST", f"/teams/{team}/projects/{project}/environments", json_body=body)

    def delete_environment(self, team: str, project: str, environment: str) -> Any:
        return self._request("DELETE", f"/teams/{team}/projects/{project}/environments/{environment}")

    def team_apps(
        self, team: str, project: str | None = None, environment: str | None = None
    ) -> list[dict]:
        params = {k: v for k, v in (("project", project), ("environment", environment)) if v}
        return self._request("GET", f"/teams/{team}/apps", params=params or None)

    def move_service(
        self, project: str, service_id: str, environment_id: str, *, env: str = "production"
    ) -> Any:
        """Refused (409) while a ``${{…}}`` variable ties it to where it is."""
        return self._request(
            "POST", f"/console/projects/{project}/services/{service_id}/move",
            json_body={"environment": environment_id}, params={"env": env},
        )

    def remove_service(
        self, project: str, service_id: str, confirm: str, *, env: str = "production", data: bool = False
    ) -> Any:
        """``confirm`` is the service's name. ``data`` also deletes a template or imported app's volumes."""
        params = {"confirm": confirm, "env": env}
        if data:
            params["data"] = "true"
        return self._request("DELETE", f"/console/projects/{project}/services/{service_id}", params=params)

    def delete_kept_data(self, project: str, kept_id: str, confirm: str) -> Any:
        """What an app left that was removed without its data. ``confirm`` is the app's name."""
        return self._request(
            "DELETE", f"/console/projects/{project}/kept-data/{kept_id}", params={"confirm": confirm}
        )

    def move_app(self, team: str, app_id: str, environment_id: str) -> Any:
        return self._request(
            "POST", f"/teams/{team}/apps/{app_id}/move", json_body={"environment_id": environment_id}
        )

    def platform_apps(self) -> list[dict]:
        return self._request("GET", "/platform/apps")

    # ── Importers (platform admin) ────────────────────────────────────────
    def import_runs(self) -> list[dict]:
        return self._request("GET", "/importers/runs")

    def import_run(self, run_id: str) -> Any:
        return self._request("GET", f"/importers/runs/{run_id}")

    def import_coolify(
        self, app_uuid: str, project: str, stage_exclude: list[str] | None = None
    ) -> Any:
        body: dict[str, Any] = {"app_uuid": app_uuid, "project": project}
        if stage_exclude is not None:
            body["stage_exclude"] = stage_exclude
        return self._request("POST", "/importers/coolify", json_body=body)

    def import_action(self, run_id: str, action: str) -> Any:
        return self._request("POST", f"/importers/runs/{run_id}/{action}")

    # ── Usage ─────────────────────────────────────────────────────────────
    def usage(self) -> Any:
        return self._request("GET", "/usage")

    def measured_usage(self, period: str = "7d", account: str = "") -> Any:
        """What was really used. With ``account``, of that account: platform admins only."""
        path = f"/admin/usage/{quote(account, safe='')}" if account else "/console/usage"
        return self._request("GET", path, params={"period": period})

    # ── Mail (Phase 2) ────────────────────────────────────────────────────
    def mail(self, refresh: bool = False) -> Any:
        return self._request("GET", "/mail", params={"refresh": "1"} if refresh else None)

    def create_mail_domain(
        self, domain: str, *, description: str = "", quota_mb: int = 10240, project: str = ""
    ) -> Any:
        body: dict[str, Any] = {"domain": domain, "description": description, "quota_mb": quota_mb}
        if project:
            body["project"] = project
        return self._request("POST", "/mail/domains", json_body=body)

    def project_mail(self, project: str) -> Any:
        """A project's mail domains, the team's of no project, and where mail can be set up."""
        return self._request("GET", f"/console/projects/{quote(project, safe='')}/mail")

    def project_dns(self, project: str, domain: str | None = None) -> Any:
        """A project's domains, and where the DNS of one of them is kept."""
        path = f"/console/projects/{quote(project, safe='')}/dns"
        return self._request("GET", path + (f"?domain={quote(domain, safe='')}" if domain else ""))

    def move_dns_domain(self, project: str, domain: str) -> Any:
        return self._request(
            "POST", f"/console/projects/{quote(project, safe='')}/dns/{quote(domain, safe='')}/move"
        )

    def let_dns_domain_go(self, project: str, domain: str) -> Any:
        """Out of the project. Its records stay."""
        return self._request(
            "DELETE", f"/console/projects/{quote(project, safe='')}/dns/{quote(domain, safe='')}"
        )

    def project_storage(self, project: str) -> Any:
        """A project's buckets and the team's of no project."""
        return self._request("GET", f"/console/projects/{quote(project, safe='')}/storage")

    def move_mail_domain(self, project: str, domain: str) -> Any:
        return self._request(
            "POST", f"/console/projects/{quote(project, safe='')}/mail/{quote(domain, safe='')}/move"
        )

    def let_mail_domain_go(self, project: str, domain: str) -> Any:
        """Out of the project. Its mailboxes and messages stay."""
        return self._request(
            "DELETE", f"/console/projects/{quote(project, safe='')}/mail/{quote(domain, safe='')}"
        )

    def delete_mail_domain(self, domain: str) -> Any:
        return self._request("DELETE", f"/mail/domains/{domain}")

    def create_mailbox(
        self,
        local_part: str,
        domain: str,
        *,
        password: str,
        name: str = "",
        quota_mb: int = 3072,
    ) -> Any:
        return self._request(
            "POST",
            "/mail/mailboxes",
            json_body={
                "local_part": local_part,
                "domain": domain,
                "password": password,
                "name": name,
                "quota_mb": quota_mb,
            },
        )

    def edit_mailbox(
        self,
        username: str,
        *,
        quota_mb: int | None = None,
        name: str | None = None,
        active: bool | None = None,
        password: str | None = None,
    ) -> Any:
        body: dict[str, Any] = {}
        if quota_mb is not None:
            body["quota_mb"] = quota_mb
        if name is not None:
            body["name"] = name
        if active is not None:
            body["active"] = active
        if password is not None:
            body["password"] = password
        return self._request("PATCH", f"/mail/mailboxes/{username}", json_body=body)

    def delete_mailbox(self, username: str) -> Any:
        return self._request("DELETE", f"/mail/mailboxes/{username}")

    def list_app_passwords(self, username: str) -> Any:
        return self._request("GET", f"/mail/mailboxes/{username}/app-passwords")

    def create_app_password(self, username: str, app_name: str = "Tetra app password") -> Any:
        return self._request(
            "POST",
            f"/mail/mailboxes/{username}/app-passwords",
            json_body={"app_name": app_name},
        )

    def delete_app_password(self, username: str, app_passwd_id: int | str) -> Any:
        return self._request(
            "DELETE", f"/mail/mailboxes/{username}/app-passwords/{app_passwd_id}"
        )

    def mail_quarantine(self, domain: str | None = None) -> Any:
        return self._request("GET", "/mail/quarantine", params={"domain": domain} if domain else None)

    def mail_domain(self, domain: str) -> Any:
        """One domain's mail: mailboxes, aliases, its DNS records checked, and the plan's usage."""
        return self._request("GET", f"/mail/domains/{domain}")

    def mail_domain_backups(self, domain: str) -> Any:
        """When a domain's mail was last backed up, and its deleted mailboxes that can come back."""
        return self._request("GET", f"/mail/domains/{quote(domain, safe='@')}/backups")

    def mailbox_backups(self, address: str) -> Any:
        return self._request("GET", f"/mail/mailboxes/{quote(address, safe='@')}/backups")

    def restore_mailbox(self, address: str, backup_id: str) -> Any:
        """Puts its mail into a new folder. `password` in the answer: the mailbox was made again."""
        return self._request(
            "POST", f"/mail/mailboxes/{quote(address, safe='@')}/restore",
            json_body={"backup_id": backup_id},
        )

    def add_mail_records(self, domain: str) -> Any:
        """Adds the domain's missing mail records where its DNS is kept here."""
        return self._request("POST", f"/mail/domains/{domain}/records")

    def mail_usage(self) -> Any:
        return self._request("GET", "/mail/usage")

    def quarantine_action(self, ids: list[int], action: str = "release") -> Any:
        return self._request(
            "POST", "/mail/quarantine/actions", json_body={"ids": ids, "action": action}
        )

    def quarantine_delete(self, ids: list[int]) -> Any:
        return self._request("POST", "/mail/quarantine/delete", json_body={"ids": ids})

    def mail_aliases(self, refresh: bool = False) -> Any:
        return self._request("GET", "/mail/aliases", params={"refresh": "1"} if refresh else None)

    def create_mail_alias(self, address: str, goto: str) -> Any:
        return self._request("POST", "/mail/aliases", json_body={"address": address, "goto": goto})

    def delete_mail_alias(self, alias_id: int | str) -> Any:
        return self._request("DELETE", f"/mail/aliases/{alias_id}")

    def mail_dkim(self, domain: str) -> Any:
        return self._request("GET", f"/mail/domains/{domain}/dkim")

    def list_mail_relayhosts(self) -> Any:
        return self._request("GET", "/mail/relayhosts")

    def create_mail_relayhost(self, hostname: str, username: str, password: str) -> Any:
        return self._request(
            "POST",
            "/mail/relayhosts",
            json_body={"hostname": hostname, "username": username, "password": password},
        )
