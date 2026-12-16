# Console stage 2: plugins in the backend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The backend declares what every plugin adds, lets the platform and each team switch plugins off, and enforces it everywhere; the new console signs in and draws its shell, Settings > Plugins and Platform admin > Plugins from those real answers.

**Architecture:** `PluginMeta` becomes the manifest. One service, `app/services/plugin_state.py`, answers "is this plugin on for this team?" from the server setting, the platform's switches and the team's switches; the route guard, GraphQL, the old pages, the scheduler and `/meta/capabilities` all ask it. The console keeps its single `api()` function and gains a real backend behind it, next to the sample one.

**Tech Stack:** FastAPI, async SQLAlchemy 2, Alembic, Strawberry GraphQL, argparse CLI and hand-written MCP; Next.js 16.2.9, React 19, Vitest 3, Playwright with the installed Chrome.

**Spec:** `docs/superpowers/specs/2026-12-15-project-first-console-design.md`, section "How plugins work".

## Global Constraints

- Work on branch `console-v2-design`. Don't push, merge or deploy. Nothing goes on the production server without the owner's go-ahead.
- Don't change `apps/web`. Nothing in `apps/console` imports from it.
- No row in `plugin_state` means on. After this ships and before anyone touches a switch, every existing endpoint behaves as today.
- A switched-off plugin's endpoints answer 404 with `code: "plugin_disabled"`. Data is kept and whatever already runs for visitors keeps running.
- The core can't be switched off. Only `core`, `domains` and `usage` may add to `menu`.
- Owners and admins switch a team's plugins; members can look. Only platform admins switch platform-wide. Every change is written to the audit log.
- MCP may list plugins but not switch them.
- Handlers stay thin, logic lives in services, new tables come with an Alembic migration. `/api/v1` uses `snake_case`.
- Interface text is plain, in sentence case, without em dashes. Write apostrophes as characters, never as entities.
- The repository is public: invented names and `.example` addresses only.
- Before writing Next code, read the matching guide in `apps/console/node_modules/next/dist/docs/`.
- Every commit message ends with the attribution line the session gives.

**Not in this stage:** projects, deployments, logs and variables on real data (stage 3); the plugins' own screens, SSO sign-in, registration and invites in the new console, the link from the AI switch to its keys (stage 4); splitting `app/api/routes.py`; plan-based plugin limits (roadmap phase 6). Two notes for stage 3: refuse Git deploys of imported and template apps first, and check every environment before deleting a project.

## Review Focus

1. A person whose sign-in expired while the panel was open: they are asked to sign in and land back on the page they were on, not on an error. (Task 7)
2. An account with two-factor sign-in: the form asks for the code. Today's console doesn't, so this is easy to copy wrong. (Task 7)
3. A wrong or core key in `PLUGINS_DISABLED`: the server starts, logs which key it ignored, and every valid key in the list still applies. (Task 2)
4. Two admins flip the same plugin at the same moment: no error for either, one row, last change wins. (Task 2)
5. The backend and console are on different versions: an item without a screen, or a saved row for a plugin that no longer exists, is left out and the rest works. (Tasks 2 and 8)

## File structure

```
app/plugins.py                       manifest types, registry, manifest rules
app/modules/core/{plugin,routes}.py  core manifest; capabilities and plugin endpoints
app/modules/{analytics,errors,uptime,jobs,apps,billing}/plugin.py   new declarations
app/modules/reseller/plugins.py      storage, ai, addons
app/models/plugin_state.py           the table
app/services/plugin_state.py         on/off answers, switching, paused work
app/api/deps.py                      sign-in and role checks moved out of routes.py, require_plugin
apps/console/src/sample/manifests.json   written from the backend's manifests by a test
apps/console/src/lib/{backend,session,safe-next,same-origin}.ts     the real connection
apps/console/e2e-real/               browser tests against a real backend
```

**Setup once.** This Mac has no environment for the backend. bcrypt 5.1.0 has no prebuilt package here, so:

```bash
uv venv --python 3.12 .venv && VIRTUAL_ENV=.venv uv pip install --only-binary :all: -r requirements.txt pytest "ruff>=0.17,<0.18"
```

Baseline on 2026-12-15 at `72d2927`: `710 passed, 7 skipped` in about 6 minutes; `ruff check .` clean. Check `df -h /` first (about 3 GB free then); stop and tell the owner below 2 GB. Never run the backend suite and Playwright at the same time.

---

### Task 1: One manifest for the backend and the console

**Files:**
- Modify: `app/plugins.py`, `app/modules/__init__.py`, every `app/modules/*/plugin.py`, `app/main.py:140-150`, `app/templates/base.html:83`
- Create: `app/modules/core/{__init__,plugin}.py`, `app/modules/{analytics,errors,uptime,jobs,apps,billing}/plugin.py`, `app/modules/reseller/plugins.py`, `apps/console/src/sample/manifests.json`
- Delete: `app/modules/dns/plugin.py`, `app/modules/plans/plugin.py`
- Modify: `apps/console/src/{contract/plugins.ts,sample/manifests.ts,sample/manifests.test.ts,sample/resolve.ts,sample/backend.ts}` and the uses of `forGitApps`
- Test: `tests/test_plugin_manifests.py`

**Interfaces:**
- Produces, in `app/plugins.py`:

```python
@dataclass(frozen=True)
class Item:
    id: str                          # "{plugin key}.{segment}"
    label: str
    order: int
    description: str = ""
    roles: tuple[str, ...] = ()      # empty: everyone
    for_git_apps: bool = False

@dataclass(frozen=True)
class Contributes:                   # one tuple[Item, ...] = () per place
    menu; project_tabs; overview_cards; project_settings; team_settings; admin_sections; new_items

PLACES: tuple[str, ...]              # the field names of Contributes
MENU_ALLOWED = frozenset({"core", "domains", "usage"})

@dataclass(frozen=True)
class PluginMeta:
    key: str                         # was `name`
    label: str
    description: str
    version: str = "1.0.0"
    requires: tuple[str, ...] = ()
    audience: Literal["team", "platform_admin"] = "team"   # replaces platform_admin_only
    core: bool = False
    pauses: str = ""                 # shown before switching off
    contributes: Contributes = Contributes()
    nav_label: str = ""              # old Jinja panel only
    nav_href: str = ""

class DeclaredPlugin:                # for plugins whose routes still live in app/api/routes.py
    def __init__(self, meta: PluginMeta) -> None: ...
    def register(self, app: FastAPI) -> None: ...   # does nothing

def problems(metas: Sequence[PluginMeta]) -> list[str]        # broken manifest rules, [] when fine
# PluginRegistry gains: get(key) -> PluginMeta | None; switchable() -> list[PluginMeta]  (core=False)
```

- Produces, in `contract/plugins.ts`: `Item` with all fields always present (`description: string`, `roles: Role[]`, `for_git_apps: boolean`), `PluginManifest.contributes: Record<Place, Item[]>`, `pauses: string` (empty when nothing stops).

**The manifests.** Copy `key`, `label`, `description`, `requires`, `pauses` and items from today's `apps/console/src/sample/manifests.ts`. Changes to it:

| Key | File | Notes |
|---|---|---|
| `core` | `core/plugin.py` | plus `admin_sections`: `core.plugins` "Plugins" 90 |
| `domains` | `domains/plugin.py` | registers the `dns` router and takes over nav "DNS", `/dns` |
| `mail`, `databases` | existing | `mail` requires `domains` |
| `analytics`, `errors`, `uptime` | own folder | |
| `cron` | `jobs/plugin.py` | |
| `templates` | `apps/plugin.py` | |
| `storage`, `ai`, `addons` | `reseller/plugins.py` | both start on, like everything else |
| `usage` | `billing/plugin.py` | replaces the `plans` plugin |
| `importers` | existing | `audience="platform_admin"`, no items yet |

`public`, `auth`, `dashboard`, `oidc`, `account`, `admin`, `workspaces` get `core=True` and no items. `PluginMeta.enabled` goes; nothing uses it.

- [ ] **Step 1: Write the failing tests.**

```python
def test_every_manifest_follows_the_rules():
    assert problems([p.meta for p in registry.plugins()]) == []

@pytest.mark.parametrize(("meta", "problem"), [
    (PluginMeta("shop", "Shop", "", contributes=Contributes(menu=(Item("shop.shop", "Shop", 1),))),
     "shop may not add to the menu"),
    (PluginMeta("shop", "Shop", "", contributes=Contributes(new_items=(Item("mail.box", "Box", 1),))),
     "mail.box doesn't start with shop."),
    (PluginMeta("shop", "Shop", "", requires=("nope",)), "shop needs nope, which doesn't exist"),
    (PluginMeta("shop", "Shop", "", contributes=Contributes(new_items=(Item("shop.a", "A", 1, roles=("boss",)),))),
     "shop.a names an unknown role: boss"),
])
def test_a_broken_manifest_is_named(meta, problem):
    assert problem in problems([meta])

def test_two_items_cannot_share_an_address(): ...      # shop.x and store.x in new_items → "new_items has two items at x"
def test_plugins_cannot_need_each_other_in_a_circle(): ... # a→b→a → "a and b need each other"
def test_switchable_plugins():  # the exact key set
    assert {m.key for m in registry.switchable()} == {"domains", "mail", "databases", "analytics", "errors",
        "uptime", "cron", "templates", "storage", "ai", "addons", "usage", "importers"}

def test_the_old_menu_is_unchanged():
    assert [(m.nav_label, m.nav_href) for m in registry.nav_items()] == [
        ("Home", "/"), ("Login", "/auth/login"), ("Dashboard", "/dashboard"), ("Mail", "/mail"),
        ("DNS", "/dns"), ("Admin", "/admin")]

def test_the_console_reads_these_manifests():
    """Rewrites the file with UPDATE_SNAPSHOTS=1, like the OpenAPI snapshot."""
    # core plus registry.switchable(), each dataclasses.asdict() without nav_label and nav_href
```

- [ ] **Step 2:** Run `.venv/bin/pytest tests/test_plugin_manifests.py`. Expected: FAIL, `cannot import name 'problems'`.
- [ ] **Step 3: Implement** the types, the rules and the declarations.
- [ ] **Step 4:** Run `UPDATE_SNAPSHOTS=1 .venv/bin/pytest tests/test_plugin_manifests.py`, then again without the variable. Expected: PASS both times.
- [ ] **Step 5: Use the file in the console.** `sample/manifests.ts` becomes the JSON import plus `STARTS_OFF = new Set(["storage", "ai"])`, so the demo still has two plugins to switch on. Leave `platform_admin` plugins out of the sample's `GET /plugins`. Delete the cases in `manifests.test.ts` that Python now checks. The existing `registry.test.ts` now proves that every item the backend declares has a screen; `admin_sections core.plugins` gets `later("Plugins", "Which plugins exist on this platform.")` until Task 9.
- [ ] **Step 6:** Run `pnpm console:check` and `.venv/bin/pytest tests/test_openapi_snapshot.py tests/test_app.py tests/test_dns.py tests/test_plans.py`. Expected: PASS, snapshot unchanged.
- [ ] **Step 7: Commit** `feat(plugins): manifests that say what each plugin adds`.

---

### Task 2: Switches that are remembered

**Files:**
- Create: `app/models/plugin_state.py`, `alembic/versions/0009_plugin_state.py`, `app/services/plugin_state.py`
- Modify: `app/models/__init__.py`, `app/config.py`, `.env.example`
- Test: `tests/test_plugin_state.py`

**Interfaces:**
- Consumes: `registry.get`, `registry.switchable`, `PluginMeta`, `Item`, `PLACES`.
- Produces:

```python
class PluginSwitch(Base):            # __tablename__ = "plugin_state"
    id, plugin_key: String(40), tenant_id: String(36) = "", enabled: bool, changed_by: String(255), changed_at
    # UniqueConstraint("tenant_id", "plugin_key"). "" is the platform: NULLs would not be unique.

PLATFORM = ""

@dataclass(frozen=True)
class PluginView: meta: PluginMeta; enabled: bool; locked: bool   # locked: off in PLUGINS_DISABLED

@dataclass(frozen=True)
class Paused:
    everywhere: bool
    teams: frozenset[str]
    def covers(self, tenant_id: str) -> bool: ...

class PluginSwitchError(Exception): message: str; status_code: int

def works(key: str, off: Collection[str]) -> bool      # not in off, and everything it needs works; core always; unknown never
def dependents(key: str, off: Collection[str]) -> list[PluginMeta]   # work now, wouldn't without key

class PluginStateService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None: ...
    async def off(self, tenant_id: str) -> frozenset[str]           # server + platform + that team; PLATFORM for the first two
    async def is_on(self, key: str, tenant_id: str) -> bool
    async def for_team(self, tenant_id: str) -> list[PluginView]    # audience "team" and on for the platform
    async def for_platform(self) -> list[PluginView]
    async def items(self, tenant_id: str, role: str) -> dict[str, list[Item]]   # every place, sorted by order
    async def switch(self, key: str, *, enabled: bool, tenant_id: str, actor: AdminUser, together: Sequence[str] = ()) -> None
    async def paused(self, key: str) -> Paused
```

- `Settings.plugins_disabled: str = ""` (env `PLUGINS_DISABLED`, comma separated) and the property `plugins_disabled_keys: frozenset[str]`, exactly as written there. `switched_off_by_server(settings: Settings) -> frozenset[str]` in the service file keeps only the keys that can be switched off and logs a warning naming the others. `create_app` calls it once after `load_plugins()`, so the warning appears at every start and not on every request.

Rules the signatures don't show:
- `items`: an item with roles is only for those roles. `admin_sections` and plugins for platform admins are only for platform admins, and follow the platform's switches, not those of the admin's own team.
- `switch` refuses with these exact reasons. Unknown key, or not available to this team: 404 `Plugin not found.` Core: 409 `The core can't be switched off.` Something it needs is off: 409 `Mail needs Domains.` Others need it and aren't in `together`: 409 `Mail needs Domains.` In the server setting: 409 `Switched off in the server's settings (PLUGINS_DISABLED).`
- Switching off writes a row for the plugin and each dependent. One audit event per changed plugin: action `plugin.switch_on` or `plugin.switch_off`, target `{team slug}/{key}` or `platform/{key}`. If nothing changes, nothing is written.

- [ ] **Step 1: Write the failing tests.** Seed two teams, `acme` and `other`, with a small async helper as in `tests/test_jobs_api.py`.

```python
def test_everything_is_on_without_rows()
def test_a_team_switch_reaches_only_that_team()          # acme: mail off; other: mail on
def test_the_platform_switch_reaches_every_team()        # and mail leaves for_team() for both
def test_a_plugin_is_off_when_one_it_needs_is_off()      # domains off for the platform → is_on("mail", acme) is False
def test_switching_off_names_what_needs_it()             # domains → 409 "Mail needs Domains."; together=["mail"] → both off
def test_switching_on_needs_what_it_needs()              # mail while domains is off → 409 "Mail needs Domains."
def test_the_core_stays_on()                             # 409, also when "core" is in PLUGINS_DISABLED
def test_changes_are_in_the_audit_log_once()             # 2 events for domains+mail; repeating the call adds none
def test_the_server_setting_wins_and_is_locked()         # PLUGINS_DISABLED=uptime → off, locked, switching on → 409
def test_unknown_names_in_the_server_setting_are_logged_and_ignored(caplog)   # "uptme,core,cron" → cron off, rest on, both names logged
def test_a_row_for_a_removed_plugin_is_ignored()         # row "gone" → for_platform() works and lacks it
def test_two_people_switching_at_once_leave_one_row()    # insert the row in a second session between read and write
def test_admin_items_follow_the_platform_not_the_team()  # with a test plugin added to the registry that has an admin item:
                                                         # off for the admin's own team → still there; off for the platform → gone; other roles → []
def test_paused_lists_teams()                            # cron off for acme → covers(acme), not covers(other); platform → everywhere
def test_the_migration_creates_the_table_and_can_run_twice()   # like tests/test_alembic.py
```

- [ ] **Step 2:** Run `.venv/bin/pytest tests/test_plugin_state.py`. Expected: FAIL, `No module named 'app.services.plugin_state'`.
- [ ] **Step 3: Implement.** The migration skips a table that `create_all` already made, as `0007` does. For the simultaneous case, insert inside `session.begin_nested()` and on `IntegrityError` update the row the other person made. Document `PLUGINS_DISABLED` in `.env.example`.
- [ ] **Step 4:** Run `.venv/bin/pytest tests/test_plugin_state.py tests/test_alembic.py && .venv/bin/ruff check .` Expected: PASS.
- [ ] **Step 5: Commit** `feat(plugins): switch plugins per platform and per team`.

---

### Task 3: Endpoints for the panel

**Files:**
- Create: `app/api/deps.py`, `app/modules/core/routes.py`
- Modify: `app/api/routes.py:294-386` (moves to `deps.py`, imported back so existing imports keep working), `app/modules/core/plugin.py`, `tests/snapshots/openapi_routes.json`
- Test: `tests/test_plugins_api.py`

**Interfaces:**
- Consumes: `PluginStateService`.
- Produces: `app/api/deps.py` with `get_current_api_admin`, `require_platform_admin`, `require_tenant_owner` unchanged, plus `require_team_manager(...) -> AdminUser` (owner, admin or platform admin, else 403 `Only owners and admins can change plugins.`).

| Endpoint | Who | Answer |
|---|---|---|
| `GET /api/v1/meta/capabilities` | signed in | `{team: {slug, name}, person: {name, email, role}, plugins: [keys that are on], items: {each place: [Item]}}` |
| `GET /api/v1/plugins` | signed in | list of `PluginOut`: the manifest without nav fields, `enabled`, `locked` |
| `PUT /api/v1/plugins/{key}` | `require_team_manager` | body `{enabled: bool, with: [keys] = []}`, answers the new list |
| `GET /api/v1/admin/plugins` | `require_platform_admin` | the platform's list, `importers` included |
| `PUT /api/v1/admin/plugins/{key}` | `require_platform_admin` | same body, answers the new list |

The team is always the signed-in person's own, so no address names a team.

- [ ] **Step 1: Write the failing tests** with an owner, an admin and a member in `acme`, an owner in `other`, and the bootstrap platform admin.

```python
def test_capabilities_say_who_is_asking_and_what_is_on()      # owner of acme: team slug, role "owner", "mail" in plugins,
                                                              # menu ids core.projects, domains.domains, core.activity, usage.usage, core.settings
def test_a_member_can_look_but_not_switch()                   # GET 200; PUT 403 with the reason; nothing changed
def test_an_admin_switches_a_plugin_for_their_team_only()     # acme loses domains.* and mail.* items, other keeps them
def test_a_refusal_gives_the_reason()                         # PUT domains {"enabled": false} → 409, detail "Mail needs Domains."
def test_a_plugin_off_for_the_platform_is_invisible_to_teams() # not in GET /plugins; PUT → 404 "Plugin not found."
def test_platform_endpoints_need_a_platform_admin()           # owner → 403 on both
def test_only_platform_admins_get_admin_items()
def test_all_five_need_a_sign_in()                            # 401
```

- [ ] **Step 2:** Run `.venv/bin/pytest tests/test_plugins_api.py`. Expected: FAIL with 404 where 200 is expected.
- [ ] **Step 3: Implement.** `PluginSwitchError` becomes an `HTTPException` in the handler.
- [ ] **Step 4:** Run `UPDATE_SNAPSHOTS=1 .venv/bin/pytest tests/test_openapi_snapshot.py`, check with `git diff` that the snapshot only gained these five routes, then run `.venv/bin/pytest tests/test_plugins_api.py tests/test_openapi_snapshot.py tests/test_auth.py tests/test_api_tokens.py tests/test_team_api.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(plugins): capabilities and plugin endpoints`.

---

### Task 4: Off means off, everywhere

**Files:**
- Modify: `app/api/deps.py`, `app/api/routes.py`, `app/main.py`, `app/routes/deps.py`, `app/api/graphql/schema.py`, `app/modules/{mail,domains,databases,importers}/plugin.py`, `app/modules/dashboard/routes.py`, `app/modules/domains/overview.py`
- Test: `tests/test_plugin_guards.py`

**Interfaces:**
- Consumes: `PluginStateService.is_on`, `.off`.
- Produces: `class PluginDisabled(Exception)` with `key` and `message` in `app/services/plugin_state.py`; `PluginStateService.ensure_on(key, tenant_id) -> None`; `require_plugin(key: str, *, level: Literal["team", "platform"] = "team")` in `app/api/deps.py`, a dependency that runs after the sign-in check; `require_plugin_page(key)` in `app/routes/deps.py` for the old pages.
- 404 body: `{"code": "plugin_disabled", "plugin": "mail", "detail": ..., "request_id": ...}`. Detail when the team switched it off: `Mail is switched off. An owner or admin can switch it on in Settings, Plugins.` For the platform: `Mail isn't available here.`

Guards go on each route as `dependencies=[Depends(...)]`, and on `include_router` for modules with their own router. Admin routes use `level="platform"`, so an admin's own team can't lock them out of platform work.

| Plugin | Routes under `/api/v1` |
|---|---|
| `domains` | `/dns*`, `/domains*` |
| `mail` | `/mail*` |
| `databases` | `/databases*` |
| `analytics` | `/apps/{project}/analytics` |
| `errors` | `/apps/{project}/errors*` |
| `uptime` | `/account/monitors*` |
| `cron` | `/jobs*` |
| `templates` | `/apps/catalog`, `/apps/install` |
| `storage` | `/storage*` |
| `ai` | `/ai/*` except `POST /ai/chat` |
| `addons` | `/cloudflare/*` |
| `usage` | `/usage`, `GET /billing/credits`, `/billing/charges`, `/billing/quote/*` |
| `usage`, platform | `/plans*`, `/billing/credits/overview`, `POST /billing/credits`, `/billing/pricing*` |
| `importers`, platform | `/importers*` |

Everything else is core. Left open on purpose because visitors or running services depend on them: `POST /ai/chat`, `GET /edge/ask`, `POST /webhooks/github/{hook_id}`, and the `/oidc` sign-in for webmail.

Reads that mix plugins leave out the part that is off and don't call its provider: `GET /dashboard`, GraphQL `dashboard`, the old `/dashboard` page (no Mailcow or Cloudflare entry, counts 0) and `GET /domains/overview` (no mail). GraphQL `dns` and `mail` return an error with `extensions.code = "plugin_disabled"`. The old `/mail` and `/dns` pages answer 404 and their links leave the old menu, filtered in `get_current_admin`, which already reads the database.

- [ ] **Step 1: Write the failing tests.** Read the routes from `app.openapi()["paths"]`, not `app.routes`: newer FastAPI versions nest included routers.

```python
PLUGIN_ROUTES: list[tuple[str, str, str]]   # (regex over "METHOD /path", key, level), from the table above
CORE_ROUTES: list[str]                      # regexes for the rest

def test_every_api_route_is_sorted():
    """A new route must be put under a plugin or the core on purpose."""
    # each operation matches exactly one of the two lists; the message names those that don't

def test_a_plugin_that_is_off_answers_404_on_all_its_routes(client):
    # everything off for the platform; each plugin route, path parameters filled with "x", body {}:
    #   status 404, code "plugin_disabled", plugin == its key
def test_a_team_switch_leaves_platform_work_alone(client)     # platform admin's own team has all off: GET /plans → 200, GET /usage → 404
def test_core_works_with_every_plugin_off(client)             # /auth/me, /dashboard, /apps, /deploys, /teams, /team, /account/tokens → 200
def test_visitors_are_not_affected(client)                    # verified domain on /edge/ask → 200; POST /ai/chat isn't plugin_disabled
def test_sign_in_is_checked_first(client)                     # GET /mail without a token, mail off → 401
def test_the_other_team_keeps_its_plugin(client)
def test_the_reason_says_who_can_switch_it_on(client)         # both detail texts
def test_graphql_dns_and_mail(client)
def test_mixed_pages_leave_out_what_is_off(client, monkeypatch)   # MailService.load_for_tenant raises if called
def test_the_old_pages_and_their_links(client)                # /mail 404, "/mail" not in the /dashboard page; same for /dns
```

- [ ] **Step 2:** Run `.venv/bin/pytest tests/test_plugin_guards.py`. Expected: the sorting, core, visitor, sign-in and other-team tests PASS already and stay as guards. The others FAIL because routes answer as before.
- [ ] **Step 3: Implement.** The handler for `PluginDisabled` sits beside the one for `QuotaExceeded` in `app/main.py`.
- [ ] **Step 4:** Run `.venv/bin/pytest > /tmp/out.txt; tail -3 /tmp/out.txt` (about 6 minutes) and `.venv/bin/ruff check .` Expected: no failures, OpenAPI snapshot unchanged by this task.
- [ ] **Step 5: Commit** `feat(plugins): a switched-off plugin answers 404 everywhere`.

---

### Task 5: Scheduled work pauses

**Files:**
- Modify: `app/services/scheduler.py`, `app/services/uptime.py:127`
- Test: `tests/test_plugin_pauses.py`

**Interfaces:**
- Consumes: `PluginStateService.paused(key) -> Paused`.
- Produces: `run_due_jobs` and `UptimeService.run_all_due` skip teams that `paused` covers. Their return values still count only what ran.

- [ ] **Step 1: Write the failing tests.**

```python
def test_jobs_of_a_team_with_cron_off_do_not_run()     # two teams, one job each: run_due_jobs returns 1, only the other team's URL is called, no JobRun for acme
def test_no_job_runs_when_cron_is_off_for_the_platform()   # 0
def test_a_job_runs_again_once_and_does_not_catch_up()     # off for 3 ticks, on again: the next matching tick runs it once
def test_uptime_checks_and_alerts_pause()                  # no probe, no notify, monitor.status unchanged
def test_backups_go_on_when_databases_is_off()             # run_scheduled_backups still returns 1, set up as in tests/test_databases.py:342
```

- [ ] **Step 2:** Run `.venv/bin/pytest tests/test_plugin_pauses.py`. Expected: the first, second and fourth FAIL; the other two PASS and stay as guards.
- [ ] **Step 3: Implement**, reading `paused` once per tick.
- [ ] **Step 4:** Run `.venv/bin/pytest tests/test_plugin_pauses.py tests/test_jobs_api.py tests/test_uptime.py tests/test_databases.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(plugins): cron jobs and uptime checks pause while off`.

---

### Task 6: Commands and MCP

**Files:**
- Modify: `tetra_cli/{client,cli,mcp}.py`
- Test: `tests/test_cli.py`, `tests/test_mcp.py`

**Interfaces:**
- Consumes: the endpoints of Task 3.
- Produces: `TetraClient.plugins(*, platform: bool = False)`, `TetraClient.switch_plugin(key: str, enabled: bool, *, together: Sequence[str] = (), platform: bool = False)`; commands `tetra plugins list|on|off`, each with `--platform`; MCP read tool `list_plugins`, whose description says that switching is done in the dashboard or CLI.

`off` lists what else goes off and what pauses, then refuses without `--yes`, as `tetra project delete` does.

- [ ] **Step 1: Write the failing tests.**

```python
def test_plugins_list_shows_state()                     # KEY, NAME, STATE, NEEDS; "off (server settings)" when locked
def test_plugins_off_explains_before_it_acts()          # domains without --yes: prints "Also switches off: Mail", exit 1, no PUT
def test_plugins_off_sends_the_dependents()             # --yes → PUT /plugins/domains {"enabled": false, "with": ["mail"]}
def test_plugins_platform_uses_the_admin_address()      # --platform → /admin/plugins/...
def test_a_switched_off_plugin_gives_its_reason()       # `tetra jobs list` with a plugin_disabled 404 → prints the detail, exit 1
def test_mcp_lists_plugins_but_cannot_switch_them()     # allow_writes=True: "list_plugins" present, no other tool name contains "plugin"
```

- [ ] **Step 2:** Run `.venv/bin/pytest tests/test_cli.py tests/test_mcp.py`. Expected: the new ones FAIL, except the reason test, which the client may already pass.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat(cli): list and switch plugins`.

---

### Task 7: The console signs in to the real backend

**Files** (under `apps/console`):
- Create: `src/lib/{backend,session,safe-next,same-origin}.ts`, `src/proxy.ts`, `src/app/api/session/route.ts`, `src/app/auth/login/page.tsx`, `src/components/auth/sign-in-form.tsx`, `src/app/error.tsx`
- Modify: `src/lib/{api-server,api-client,errors}.ts`, `src/app/api/proxy/[...path]/route.ts`, `src/app/(console)/layout.tsx`, `src/components/shell/account-menu.tsx`, `src/components/project/card.tsx`
- Test: `src/lib/{backend,safe-next,api-server}.test.ts`, `src/app/api/{proxy/proxy,session/session}.test.ts`, `src/components/auth/sign-in-form.test.tsx`

**Interfaces:**
- Produces:

```ts
// backend.ts: BACKEND_API_BASE_URL, default http://127.0.0.1:8088/api/v1; no cache; 30 s limit;
// sends X-Forwarded-Proto: https, as apps/web does, or production redirects the call
export async function callBackend(path: string, init: ApiInit, token?: string): Promise<{ status: number; body: unknown }>
// api-server.ts
export async function send<T>(path: string, init?: ApiInit): Promise<T>   // for route handlers: throws ApiError
export async function api<T>(path: string, init?: ApiInit): Promise<T>    // for screens: a 401 leads to sign-in
// session.ts
export const SESSION_COOKIE = "tetra_host_console_session"                // the same cookie as apps/web
export async function readToken(): Promise<string | undefined>
// safe-next.ts
export function safeNext(value: unknown): string                          // an address in this panel, else "/projects"
// same-origin.ts
export function isSameOrigin(request: Request): boolean                   // Sec-Fetch-Site is absent or "same-origin"
// errors.ts: NotConnectedError becomes UnreachableError, "The server didn't answer. Try again."
```

Behaviour:
- `TETRA_SAMPLE_DATA=1` uses the sample as today; anything else uses the backend. In the sample, the sign-in page leads to `/projects`.
- `src/proxy.ts` puts the requested address in the request header `x-tetra-path`, replacing any the browser sent. `api()` uses it on a 401: `/auth/login?next=…`. In the browser, `api-client` does the same with the current address.
- `POST /api/session` `{email, password, code?}`: 204 and the cookie (`httpOnly`, `sameSite=lax`, `secure` in production, 12 hours, the life of the token). The backend's `2fa_required` becomes 401 `{needsCode: true, detail: "Enter the code from your authenticator app."}`. `DELETE` removes the cookie.
- The proxy and the session route refuse anything but GET when `isSameOrigin` is false (403). Customers' apps can live on sibling addresses, where `sameSite=lax` doesn't protect. The proxy also refuses `.` and `..` in a path (400), so it can't leave `/api/v1`.
- `src/app/error.tsx` covers the layout, so a failed capabilities request shows "This page couldn't be loaded" with **Try again**. It and `(console)/error.tsx` share one component. The layout's own "Not connected" page goes.
- `card.tsx` catches errors, so it must pass on Next's redirect with `unstable_rethrow`.
- The sign-in page: heading "Sign in", Email, Password, then Code only when asked for. The account menu gets a working **Sign out**.

- [ ] **Step 1: Write the failing tests.**

```ts
// safe-next: "/settings/plugins?x=1" stays; undefined, "", "https://a.example", "//a.example", "/\\a.example", "/auth/login" → "/projects"
// backend
it("sends the token and the forwarded protocol")
it("turns a network failure into UnreachableError")        // fetch rejects, and a timeout
it("keeps the status when the answer isn't JSON")           // a 502 HTML page → ApiError 502 with the standard text
// api-server
it("uses the backend when sample data is off")
it("sends an expired session to sign in, and back")         // 401, header "/settings/plugins" → redirect "/auth/login?next=%2Fsettings%2Fplugins"
it("passes a 401 on from a route handler")                  // send() throws ApiError 401, no redirect
// proxy: "refuses a change from another site" (text/plain POST, Sec-Fetch-Site: same-site → 403, fetch not called),
//        "refuses to leave the API" (["..", "graphql"] → 400), "answers 503 when the server is away"
// session: "sets the cookie and never returns the token", "asks for the code", "keeps the reason of a refusal", "signs out"
// form: "asks for the code only when the account needs one", "shows why it failed and keeps the email", "goes to the page that was asked for"
```

- [ ] **Step 2:** Run `pnpm console:test`. Expected: the new files FAIL on missing modules.
- [ ] **Step 3: Implement.** Read the guides for `proxy`, `error` and `unstable_rethrow` first.
- [ ] **Step 4:** Run `pnpm console:check` and `pnpm console:build`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(console): sign in and talk to the real backend`.

---

### Task 8: Shell and plugin manager on real answers

**Files** (under `apps/console`):
- Modify: `src/contract/plugins.ts`, `src/lib/{capabilities,api-server,errors}.ts`, `src/sample/backend.ts`, `src/plugins/core/{plugin-manager,projects-screen}.tsx`, `src/components/project/project-frame.tsx`
- Test: `src/lib/{capabilities,api-server}.test.ts`, `src/plugins/core/{plugins-screen,projects-screen}.test.tsx`

**Interfaces:**
- Consumes: the answers of Task 3, `screenFor`, `send`.
- Produces: `Capabilities` gains `plugins: string[]`; `PluginState` gains `locked: boolean`; `class NotBuiltError extends Error` in `errors.ts`.

- `getCapabilities` leaves out items without a screen, so menus never lead nowhere.
- With a real backend, every `/console/…` path throws `NotBuiltError` without a request, and the proxy answers 501. `ProjectsScreen` and `ProjectFrame` then show the "This screen isn't built yet." panel, titled "Your projects" with the text "Every site and app you run, with its deployments and settings." Invented data never appears. Stage 3 removes this error.
- A second switch while one is saving waits its turn. Today it is silently dropped, which a real network makes noticeable.

- [ ] **Step 1: Write the failing tests.**

```ts
// capabilities
it("leaves out an item that has no screen")                 // backend adds "domains.new-thing" to the menu: gone, the rest stays, reported once
// api-server
it("doesn't ask the real backend for projects yet")         // NotBuiltError, fetch not called
// projects-screen
it("says that projects aren't there yet")                   // and shows no project
// plugins-screen
it("saves two quick switches one after the other")          // Analytics, Errors while the first PUT hangs: 2 PUTs in order, both off
it("undoes only the one that failed")                       // first PUT refused, second fine
it("shows the server's reason when a plugin vanished")      // 404 "Plugin not found." beside the switch, then refreshes
```

- [ ] **Step 2:** Run `pnpm console:test`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4:** Run `pnpm console:check`, then `pnpm --dir apps/console exec playwright test`. Expected: PASS, the 29 browser tests on sample data unchanged.
- [ ] **Step 5: Commit** `feat(console): shell and plugins from real capabilities`.

---

### Task 9: Platform admin decides which plugins exist

**Files** (under `apps/console`):
- Create: `src/app/(console)/admin/[section]/page.tsx`, `src/plugins/core/platform-plugins-screen.tsx`
- Modify: `src/app/(console)/admin/page.tsx` (leads to the first section), `src/plugins/core/{index.ts,plugin-manager.tsx}`, `src/sample/{store,backend,resolve}.ts`
- Test: `src/plugins/core/platform-plugins-screen.test.tsx`, `src/sample/backend.test.ts`, `e2e/flows.spec.ts`

**Interfaces:**
- Consumes: `GET` and `PUT /admin/plugins`, item `core.plugins` in `admin_sections`.
- Produces: `PluginManager` takes `scope: "team" | "platform"`. The sample store gets `offEverywhere: Set<string>`.

On platform scope: the text is "Switch off a plugin and it disappears for every team. Its data is kept.", switching off always asks first ("Switch off Mail for every team?"), there is no panel map, and a locked plugin has a disabled switch with "Switched off in the server's settings."

- [ ] **Step 1: Write the failing tests.**

```ts
it("asks before switching off for every team")              // also for a plugin that pauses nothing
it("can't change a plugin the server settings switched off")
it("sends the change to the platform's address")            // PUT /admin/plugins/mail
// sample backend: "hides a plugin from teams when the platform switched it off"; 403 on /admin/plugins for other roles
// e2e: "a platform admin removes a plugin for everyone": off in /admin/plugins → gone from /settings/plugins and the menu
// page: anyone else sees "Only platform admins can open this page." at /admin/plugins too
```

- [ ] **Step 2:** Run `pnpm console:test`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** Add `/admin/plugins` to the screens in `e2e/quality.spec.ts`.
- [ ] **Step 4:** Run `pnpm console:check` and Playwright. Expected: PASS in light, dark and at 375 px.
- [ ] **Step 5: Commit** `feat(console): platform admin chooses the plugins`.

---

### Task 10: Both halves together in a browser, and the docs

**Files:**
- Create: `apps/console/playwright.real.config.ts`, `apps/console/e2e-real/{start,plugins.spec}.ts`, `.torsor/architecture/decisions/0020-plugins-declare-the-panel-and-are-switched-per-platform-and-team.md`
- Modify: `apps/console/{package.json,tsconfig.json,.gitignore,eslint.config.mjs,README.md}`, `.github/workflows/ci.yml`, `CLAUDE.md`, `docs/OPERATIONS.md`, `docs/architecture/roadmap.md`

**Interfaces:**
- Consumes: everything above.
- Produces: `pnpm --dir apps/console test:real`. It starts the backend on port 8099 with a new SQLite file in a temporary folder, `SCHEDULER_ENABLED=false`, a generated admin password and the interpreter in `TETRA_PYTHON` (default `.venv/bin/python` in the root), and the console on 3101 with `TETRA_NEXT_DIST_DIR=.next-real`, so it runs beside a normal dev server. `start.ts` adds a team with an owner and a member through the API. List `.next-real` types in `tsconfig.json` first, or Next rewrites that file.

- [ ] **Step 1: Write the tests.**

```ts
test("signs in, and says why when the password is wrong")
test("opens the page that was asked for after signing in")        // /settings/plugins while signed out
test("switches Domains and Mail off for a team, and back on")     // gone from the menu, still gone after a reload,
                                                                  // /api/proxy/domains answers 404 plugin_disabled, back after switching on
test("a member sees the switches but can't use them")
test("a plugin the platform switched off is gone for every team")
test("signs out")                                                 // /projects leads to sign in
```

- [ ] **Step 2:** Run `pnpm --dir apps/console test:real`. Expected: PASS. Then prove that the tests bite: remove the `domains` guard from `GET /domains`, see the third test FAIL, put it back.
- [ ] **Step 3: CI.** The console job sets up Python 3.12, installs `requirements.txt` and runs `test:real` after the sample tests.
- [ ] **Step 4: Docs.** ADR 0020 in the format of 0019: two levels instead of the roadmap's one, no row means on, what keeps running, why `""` marks the platform. `CLAUDE.md`: the manifest, `require_plugin`, "sort every new route in `tests/test_plugin_guards.py`", the new commands, and that the console now runs on sample data or a real backend. `OPERATIONS.md`: `PLUGINS_DISABLED` and migration 0009. Roadmap: the toggle and `/meta/capabilities` are done, at both levels. Console README: starting it against a real backend, and manifests now come from Python.
- [ ] **Step 5: Run everything**, one after the other: `.venv/bin/pytest`, `.venv/bin/ruff check .`, `pnpm console:check`, `pnpm console:build`, both Playwright suites, `pnpm web:check`. Expected: all pass, and `git diff 72d2927 -- apps/web scripts` is empty.
- [ ] **Step 6: Look at it** in the browser against a local backend: sign in, switch, Platform admin, light and dark, 375 px. Then stop what was started.
- [ ] **Step 7: Commit** `test(console): plugins against a real backend; docs`.

## Done when

- Switching any plugin off removes its items from the console and its endpoints answer `plugin_disabled` in the API, CLI, MCP and GraphQL; switching it on restores both and loses nothing.
- One team's switches never affect another team.
- The owner can sign in to the new console on a local backend and use Settings > Plugins and Platform admin > Plugins.
- All checks in Task 10, Step 5 are green.
