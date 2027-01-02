# GitHub with One Click, Step 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A team connects GitHub with one click, picks a repository, and every push to its branch is deployed, with no key and no webhook to copy.

**Architecture:** A switchable plugin `github` owns the GitHub App, the connections, the proven repositories and the links between apps and repositories. The core learns of no plugin: `app/services/code_hosts.py` is a seam at which a plugin says how the code of an app is read, and two new manifest places let it draw its part in "App from Git" and in an app's Git settings. The console receives people who come back from GitHub and hands the code to the API in a POST.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, Alembic, httpx, cryptography (RS256 is already in `app/services/oidc_keys.py`), Next.js 16.

**Spec:** `docs/superpowers/specs/2027-01-02-github-one-click-design.md`

## Global Constraints

- SQLite 3.26 and PostgreSQL: no `RETURNING`, no `FILTER`, no `NULLS FIRST`, under 999 parameters. Tables only by Alembic.
- No network call while a database session is open for writing. Commit, ask, then write.
- No token, code, secret or private key in a log, an answer, an audit event, a process argument, `.git` or an exception's text.
- Provider calls go through `request_json`; GitHub's own words never reach people.
- Interface in English, plain words, sentence case, no em dashes, "team" and never "tenant".
- Every write leaves an audit event (`github_app.*`) and is sorted in the guard and audit tests.
- The sample backend answers what the real one answers. Nothing outside `src/plugins/` imports a plugin.
- No test reaches GitHub. Nothing is registered at GitHub without the owner.

## Decisions beyond the spec

1. **Proof and link are two things.** Proof: this team may read this repository. Link: this app uses it. One function makes tokens; it takes team and app, never an installation, repository or address from its caller.
2. **The address of a linked app's code comes from GitHub's answer to the token request**, by the repository's number. Names are only shown. Without a token the deployment fails: no deploy key, no panel token, no anonymous read.
3. **`head_seen`, not the live commit, says what was missed.** Otherwise a restart would undo a rollback.
4. **Access that was taken away stays away.** Removed at GitHub means the proof is deleted; a repository given back needs a new trip. Suspended only pauses.
5. **A proof older than 7 days doesn't make a new link** until the list is refreshed, which is a trip without a click for somebody who allowed it before. Apps that are linked go on, as the spec says.
6. **Members can't change the Git and build settings of a linked app**, since those decide what of a private repository is published.
7. **Previews are off for every new link**, also when an app moves over from its own webhook, unless the request says otherwise.
8. **`deployments: write` is asked for at once**, though only step 2 uses it. Asking later makes every customer approve again.
9. **Missed pushes are looked for at the start and once an hour**, one app after another.
10. Imported and marketplace apps have no button; they aren't built from Git here.

## Review Focus

- The repository was renamed and somebody else took the old name: the next deployment reads the renamed one, never the stranger's.
- The first deployment of an app fails, and the next push fixes it: that push is deployed.
- The owner rolled back, then the panel restarts: nothing is deployed.
- A company takes a repository away and gives it back months later: the old team doesn't get it back by itself.
- The plugin is switched off while linked apps deploy: the site stays, the deployment says why, and switching on needs no setup.

---

### Task 1: The seam in the core

**Files:** Create `app/services/code_hosts.py`; modify `app/modules/deploys/{work,service,hooks,app_settings,pushes}.py`, `app/modules/console/app_page.py`, `app/services/{builder,deployment_history}.py`, `tests/deploy_fakes.py`; test `tests/test_code_hosts.py`.

**Interfaces, produces:**
```python
@dataclass(frozen=True, slots=True)
class WayIn:
    address: str                       # https://github.com/acme/shop
    token: str = field(repr=False)

class CodeHost(Protocol):
    async def uses(self, session, tenant_id: str, app: str) -> bool: ...
    async def way_in(self, tenant_id: str, app: str) -> WayIn: ...     # raises BuildError; opens its own sessions
    async def source_changed(self, session, tenant_id: str, app: str, repository: str, branch: str) -> None: ...
    async def app_gone(self, session, tenant_id: str, app: str) -> None: ...

def add_host(host: CodeHost) -> None
async def host_of(session, tenant_id: str | None, app: str) -> CodeHost | None
async def source_changed(...); async def app_gone(...)               # tell every host
```
`Builder.with_token(token: str) -> Builder` (a copy; `_scrub` and `_git_for` then cover the token). `DeploysService.start_deploy_for_tenant(..., together: Callable[[AsyncSession, str], Awaitable[None]] | None = None)`, called with the stack's name in the same transaction, after `forget_app` and `drop_other_hooks`.

- [ ] **Step 1: Failing tests** with a fake host: `test_an_app_of_a_host_is_read_only_through_it` (builder gets the host's address and token; `access is None`, `panel_access is False`, though a deploy key and a panel token exist), `test_a_host_that_refuses_fails_the_deployment_without_git`, `test_a_preview_asks_for_its_app`, `test_the_first_deployment_already_has_its_way_in`, `test_together_is_undone_with_a_refused_deployment`, `test_a_new_app_of_that_name_starts_without_the_host`, `test_own_webhooks_of_such_an_app_are_refused` (`DeployHooks.create` and `settings/git/pushes` answer 409, `heard` ignores), `test_a_member_cant_change_how_it_is_built` (403 through `/deploys/.../settings` and the console), `test_the_token_isnt_in_log_error_or_arguments` (plain and base64).
- [ ] **Step 2:** `one.sh gh1 tests/test_code_hosts.py`. Expected: import error, then failures.
- [ ] **Step 3:** Implement. `app_gone` is called in `forget_app`, which both a removal and a taken name go through. `way_in` is asked inside the app's turn, after `_read`, with no session open.
- [ ] **Step 4:** The new tests and `test_private_deploys.py test_builder.py test_panel_access.py test_deploy_hooks.py test_deploys.py` pass.
- [ ] **Step 5:** Commit `refactor(deploys): a plugin can say how the code of an app is read`.

### Task 2: Tables and the GitHub client

**Files:** Create `app/models/github.py`, `alembic/versions/0039_github.py` (down `0035_popular_repos`, changed when main is merged in), `app/services/github_app.py`; test `tests/test_github_client.py`, `tests/test_github_models.py`, `tests/github_fakes.py`.

**Tables:** `github_app` (one row `panel`: app_id, slug, name, page, client_id, client_secret_enc, webhook_secret_enc, private_key_enc, base_url, console_url, made_at, heard_at, problem), `github_trips` (state_hash unique, kind, person_id, tenant_id, sign_in_hash, replaces, verifier_enc, back_to, expires_at, used_at), `github_connections` (tenant_id + installation_id unique, app_id, account, login, connected_by, connected_at, suspended), `github_repositories` (tenant_id + repository_id unique, installation_id, full_name, private, default_branch, pushed_at, proven_at), `github_links` (tenant_id + project unique, app_id, installation_id, repository_id, full_name, pushes, previews false, head_seen, tried, lost, note), `github_deliveries` (delivery_id + tenant_id + project key, at). GitHub's numbers are `BigInteger`.

**Produces:**
```python
class GitHubApp:
    def __init__(self, keys: AppKeys, transport=None)
    @staticmethod async def convert(code: str, transport=None) -> dict
    async def person(self, code: str, verifier: str) -> PersonsView    # exchange; async context, revokes the token at the end
    async def token(self, installation_id: int, repository_id: int) -> tuple[str, str]   # token, full_name
    async def head(self, installation_id: int, repository_id: int, branch: str) -> str | None  # None: no such branch
    async def readable(self, installation_id: int) -> set[int]
class AccessGone(Exception)    # 404, or 403/422 that isn't a limit
class NotNow(Exception)        # no answer, 5xx, 429, 403 with x-ratelimit-remaining: 0
class SetupBroken(Exception)   # 401 for the app's own key
```

- [ ] **Step 1: Failing tests:** the JWT (RS256, `iss` is the client id, `iat` 60 s back, `exp` at most 9 minutes ahead); the token request always names one repository and `contents: read`; an answer with another or no repository is refused; each status goes to its exception; `max_attempts=1`; a person's repositories count only with `permissions.admin is True`, over several pages, and a failed page saves nothing; the person's token is revoked also after an error; an error's text never holds GitHub's answer; migration up, down, up.
- [ ] **Step 2–4:** Fail, implement, pass, on SQLite and PostgreSQL.
- [ ] **Step 5:** Commit `feat(github): tables and a client for a GitHub App`.

### Task 3: Setting up, connecting, disconnecting

**Files:** Create `app/modules/github/{__init__,plugin,api,schemas,trips,setup,connecting}.py`; modify `app/modules/installed.py`, `app/models/__init__.py`, `app/observability.py` (httpx to WARNING), `app/services/scheduler.py` (tidy), guard, audit and manifest tests; test `tests/test_github_connect.py`.

**Endpoints:** `GET /admin/github`; `POST /admin/github/setup {organization, replace}` → `{address, manifest}`; `POST /admin/github/setup/finish {code, state}`; `GET /github`; `POST /github/connect {back_to}` → `{address}`; `POST /github/connect/finish {code, state}` → `{back_to, install}`; `GET /github/repositories?search&page`; `DELETE /github/connections/{id}`. Platform endpoints: `require_platform_admin`, `require_sign_in`, `require_plugin("github", level="platform")`. Team writes: `require_team_manager`, `require_sign_in`, `require_plugin("github")`.

- [ ] **Step 1: Failing tests**
  - A trip: no state, another person's, another team's, of the other kind, used twice, expired, after signing out and in, by somebody who became a member, and two at once (`tests/two.py`): all refused with one and the same message, and GitHub wasn't asked.
  - Setup: refused without public https `BASE_URL` and `CONSOLE_URL`; a second one needs `replace`, and then connections and links are lost; the keys are encrypted and in no answer; the manifest has exactly the addresses, events `push, repository`, permissions `contents: read, metadata: read, deployments: write`, `public: true`, a name of at most 34 characters.
  - Connecting: the normal sign-in first; without an installation the answer leads to the installation with a new trip; a second person adds and takes nothing away; a list tells how many repositories were left out; an API key and an AI app get 403.
  - Two teams on one installation see only their own repositories; disconnecting one sends no DELETE for the installation and leaves the other alone.
- [ ] **Step 2–4:** Fail, implement, pass. The use of a trip is committed before GitHub is asked.
- [ ] **Step 5:** Commit `feat(github): a platform admin sets it up, and a team connects with one click`.

### Task 4: Apps from the list, and pushes

**Files:** Create `app/modules/github/{links,hearing,missed}.py`; modify `app/modules/console/{api,service}.py`, `app/modules/deploys/service.py`, `app/services/scheduler.py`, `scripts/install.sh`; test `tests/test_github_links.py`, `tests/test_github_pushes.py`, `tests/test_github_missed.py`.

**Endpoints:** `POST /github/apps {repository_id, name, project, environment, branch, pushes, previews}` → `AppAdded`; `GET|PUT|DELETE /console/projects/{slug}/github?env&app` (link of one app; PUT `{pushes, previews}` moves it over or changes it and answers the old webhook's address); `POST /webhooks/github-app`.

- [ ] **Step 1: Failing tests, links:** another team's repository number answers 404 and GitHub saw no request; an old proof asks for a refresh; a member gets 403; moving over deletes the old hooks in the same transaction and a correctly signed push to the old address is 404; `head_seen` is the branch's present head and nothing is deployed; a changed repository or branch in the settings moves or ends the link.
- [ ] **Step 2: Failing tests, pushes:** signature before JSON; installation, repository and branch must all match (same name with another number, same number with another installation, a fork: 200 ignored, no row); the same delivery twice, and two at once, deploy once; a refused app gives its claim back; a suspended team is passed over while another deploys; a push after a failed first deployment deploys; a push while one waits adds none, while one builds adds one; branch longer than 120 letters is ignored on both databases; deleted branch removes its preview; the answer comes before Docker is asked; `installation` deleted, suspended, unsuspended and `installation_repositories` removed with a list and with an empty one; taken away and given back: nothing deploys.
- [ ] **Step 3: Failing tests, missed:** a missed push deploys; after rollback, make live, a failed and a cancelled version nothing does; an interrupted one is tried once more and never a third time; stopped teams, lost links, pushes off and the plugin off are passed over; a failure at one app doesn't stop the next.
- [ ] **Step 4:** Implement, pass, on SQLite and PostgreSQL. `client_max_body_size 25m` for the webhook's address in `write_vhost`.
- [ ] **Step 5:** Commit `feat(github): an app from a picked repository, deployed on every push`.

### Task 5: Console

**Files:** `app/plugins.py` (places `git_sources`, `git_settings`), `app/modules/core/api.py`; `apps/console`: `src/contract/{plugins,github}.ts`, `src/lib/{github,leave-for,format}.ts`, `src/app/auth/github/{setup,callback}/route.ts`, `src/plugins/github/*`, `src/plugins/registry.ts`, `src/lib/open-screen.ts`, `src/plugins/core/{new-project-screen,git-section,activity-words,panel-map}.tsx`, `src/sample/{github,store,backend}.ts`, `e2e/{github,quality}.spec.ts`.

- [ ] **Step 1: Failing tests:** coming back (wrong state, cancelled, asked an owner, server away, signed out: each a fixed text, never one from the address; a 303 to a path of the panel or to `https://github.com/`); the picker (search, private, already deployed as an app, default branch, one Deploy at a time, empty, GitHub away, member, not connected, not set up); Git settings (own webhook → connection, lost, plugin off); platform page (not set up, set up, another address than registered, last heard).
- [ ] **Step 2:** Implement. The address form opens while GitHub isn't set up, so today's tests and habits stay.
- [ ] **Step 3:** vitest, eslint, tsc, Playwright `github quality shell projects`, and the real backend with a stand-in for GitHub.
- [ ] **Step 4:** Commit `feat(console): connect GitHub and pick a repository`.

### Task 6: Commands, AI apps, documents

- [ ] `tetra github show` and `tetra github disconnect ACCOUNT --yes`; AI tool `github_connections` (read only); test that no tool connects, disconnects or sets up.
- [ ] `docs/OPERATIONS.md` "GitHub" (setting up, what is asked for and why, body size at nginx, what happens when access ends), `CLAUDE.md`, ADR 0037.
- [ ] Commit `docs(github): commands, AI tool and documents`.

### Task 7: Proof

- [ ] Whole backend suite, PostgreSQL files, all console tests, ruff, eslint, tsc.
- [ ] Independent review of the whole branch with the Review Focus above; each fix with a test that failed first; suites again.
- [ ] Pictures, wide and phone. Then ask for the PR.

Left for the owner after the deploy: press "Set up GitHub" once, as the one who should own the app at GitHub (an organization is better than one person's account).
