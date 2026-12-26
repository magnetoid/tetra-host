# AI apps connect by signing in: implementation plan, part 1

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Claude, Claude Code and ChatGPT connect to `{BASE_URL}/mcp` with a sign-in in the console, without a key.

**Architecture:** The backend answers OAuth's metadata, token and revoke addresses and checks every request to connect; the console shows the screen at `/connect`. A connection is a row of `api_tokens` (`kind = mcp`) with a `client_id`; its codes and tokens are in two new tables.

**Tech stack:** FastAPI, async SQLAlchemy, Alembic, httpx; Next.js 16, React 19, Vitest, Playwright. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-25-ai-apps-sign-in-design.md`, parts 2 (newer MCP) and 3 (tools) get plans of their own.

**Starts from** `origin/main` once pull request 78 (`copies-of-everything`, migration `0027_mail_backups`, ADR 0027) is merged, or from that branch if it is still open; its own pull request then waits for 78. Branch `ai-apps-sign-in`. It takes migration `0028` and ADR `0028`, not the `0025` that the spec names. The approvals design (`2026-12-26-ai-apps-approvals-design.md`), built next, takes the ones after: this plan keeps two choices, but stores and sends them so that a third fits.

Checked on 26 December 2026 against the code, the MCP standard of 2026-07-28 and what Claude, Claude Code and ChatGPT publish.

## Global constraints

- Code 60 seconds, once. Access token 1 hour. Lost-answer grace 60 seconds. Connection: 90 days after its last use, at most 365 days after it was made.
- Scopes `tetra:read`, `tetra:write`. `resource` is `{BASE_URL}/mcp`, assumed when missing or empty, `invalid_target` when different; scheme and host are compared without regard to case, the path exactly. PKCE `S256` required.
- `redirect_uri`: `https:`, or `http:` on `localhost`, `127.0.0.1`, `[::1]`. Port ignored only for those three.
- Secrets are stored as SHA-256 only and never logged. Prefixes: `tetra_code_`, `tetra_access_`, `tetra_refresh_`.
- Tests never call a provider or the network. Tests don't import `tests.conftest`.
- Interface text: plain words, sentence case, no em dashes, "team" and never "tenant". Client components import no server ones. No file outside `apps/console/src/plugins` imports a plugin.
- The sample backend answers what the real one does. Every new `/api/v1` route is sorted in `tests/test_plugin_guards.py`.
- What an app asks for in `scope` decides nothing. An empty parameter counts as missing, unknown ones are ignored, one that comes twice is `invalid_request`.

## Review focus

- An app that calls itself something like "Claude" with control or right-to-left characters in the name: they are removed, and the host is always shown.
- Two refreshes at the same moment: exactly one pair ends up valid, and the connection lives.
- `redirect_uri` that already has a query: ours is added with `&`, nothing is lost.
- A person signs in as somebody else in another tab between the screen and "Connect": the connection belongs to whoever is signed in when they click, so the screen sends the person's id along and a different one is refused.
- The app's metadata address answers slowly, without end or with a redirect: the person gets a clear page within 6 seconds.

---

### Task 1: Fetching what an app says about itself

**Files:** create `app/services/public_fetch.py`, `app/modules/mcp/clients.py`; test `tests/test_ai_app_clients.py`.

**Produces:**
- `async fetch_public_json(url: str, *, resolve=…, transport=None) -> tuple[dict, httpx.Headers]`, raises `FetchRefused(reason: str)`.
- `@dataclass AiAppClient: client_id, name, host, redirect_uris: tuple[str, ...]`
- `async describe(client_id: str, person_id: str, limiter) -> AiAppClient`, raises `NotVerified(message)`.
- `redirect_allowed(client: AiAppClient, redirect_uri: str) -> bool`

- [ ] **Step 1: Failing tests.** `resolve` and `transport` are injected.
  - `test_only_public_https_addresses`, parametrized: `http://a.example/x`, `https://a.example:8443/x`, `https://u:p@a.example/x`, `https://a.example` (no path), `https://a.example/x#y`, `https://a.example/../x`, `https://127.0.0.1/x` and `https://ä.example/x` raise `FetchRefused`.
  - `test_private_addresses_are_refused`, parametrized: `10.0.0.1`, `127.0.0.1`, `169.254.169.254`, `100.64.0.1`, `224.0.0.1`, `0.0.0.0`; also when a public one stands beside it.
  - `test_the_checked_address_is_the_one_used`: the request's URL host is the resolved IP, `Host` and `extensions["sni_hostname"]` are the name.
  - `test_redirects_big_and_other_answers_are_refused`: 302; any status but 200; 200 with 10,241 bytes; `text/html`; a JSON list. `application/json` and `application/*+json` are accepted, with or without a charset.
  - `test_a_slow_answer_ends`, parametrized: a `resolve` that never returns, headers that never come, a body that sends one byte at a time without end. With the limit at 0.2 seconds `FetchRefused` comes within 1 second. The constant is `LONGEST_SECONDS = 5`, and the test checks it.
  - `test_only_apps_that_may_come_without_a_key`: accepted when `token_endpoint_auth_methods_supported` holds `none` (ChatGPT, whatever its single field says), when that list is missing and `token_endpoint_auth_method` is `none` (Claude, Claude Code), and when both are missing. Otherwise `NotVerified("This app signs its requests with a key, which Tetra doesn't check yet. Connect it with a key from the AI apps page.")`.
  - `test_client_id_must_match_exactly`; `test_required_fields`: without a `client_name` that is text, or without at least one entry in `redirect_uris`, `NotVerified`; `test_control_characters_leave_the_name` (`"Cl\u202eaude\n"` becomes `"Claude"`), at most 60 characters, and the host when nothing is left.
  - `test_redirects`, parametrized: the documents of Claude, Claude Code and ChatGPT from the spec's date. `http://localhost:53111/callback` allowed for Claude Code; `http://localhost:1/other`, `https://claude.ai/api/mcp/auth_callback/` and `http://claude.ai/api/mcp/auth_callback` not; `javascript:alert(1)`, `http://evil.example/`, `data:` and an address with a `#` part never, even if listed.
  - `test_kept_as_long_as_the_headers_say`: `max-age=10` is kept 300 seconds, `max-age=999999` one day, a failure not at all.
  - `test_ten_fetches_in_five_minutes_for_each_person`: the 11th raises `NotVerified`; a kept description doesn't count.
- [ ] **Step 2:** Run `.venv/bin/python -m pytest -q tests/test_ai_app_clients.py`. Expected: import error.
- [ ] **Step 3:** Implement. Resolve IPv4 only (`socket.AF_INET`, in a thread) and require `is_global and not is_multicast` for every address, so that no form of IPv6 hides a private one. `trust_env=False`, `follow_redirects=False`. The whole fetch is under `asyncio.timeout(5)`, reading the stream and stopping past 10,240 bytes. The cache is in memory, at most 200 entries, oldest out.
- [ ] **Step 4:** Tests pass, `ruff check .` clean. Commit `feat(mcp): read what an AI app says about itself`.

### Task 2: Connections, codes and tokens

**Files:** create `app/models/ai_app.py`, `alembic/versions/0028_ai_app_sign_in.py`, `app/modules/mcp/connections.py`; modify `app/models/__init__.py`, `app/models/api_token.py`, `app/services/{api_tokens,scheduler}.py`, `app/api/deps.py`, `app/modules/mcp/service.py`; test `tests/test_ai_app_connections.py`.

**Consumes:** nothing from Task 1.

**Produces:**
- `ApiToken.client_id: str` (500, not null, default `""` and `server_default=""`: the old version still adds keys between the migration and the restart).
- `async allowed(session, scope: str, tenant_id) -> Literal["read", "full"]` in `app/modules/mcp/service.py`: the stricter of the connection's scope and the team's setting. What it doesn't know is `read`.
- `AiAppCode(id, code_hash unique, connection_id, redirect_uri, challenge, expires_at, used_at)`
- `AiAppToken(id, connection_id, kind "access"|"refresh", token_hash unique, came_from (id of the refresh token it was given for, or ""), created_at, expires_at | None, used_at | None, replaced: bool)`
- `Connections(session)`:
  - `async start(person, *, client_id, name, scope: Literal["read", "full"], redirect_uri, challenge) -> str` (the code)
  - `async redeem(code, *, client_id, redirect_uri: str | None, verifier) -> Tokens`; `None` means that the app didn't send it, as OAuth 2.1 allows. When sent, it must equal the stored one.
  - `async refresh(token, *, client_id) -> Tokens`
  - `async by_access(token) -> ApiToken | None`
  - `async end(token, *, client_id) -> None`
  - `async free_name(person, wanted) -> str` ("Claude", "Claude 2", …)
- `Tokens(access, refresh, expires_in=3600, scope)`; `Paused` and `InvalidGrant` exceptions; `async tidy(now) -> None`.

- [ ] **Step 1: Failing tests.**
  - `test_a_code_gives_a_pair_once`; the second use raises `InvalidGrant` and the connection is `revoked`. Here and for stolen tokens the exception leaves `session_scope()` and a new session reads the connection: `pytest.raises` stands outside the `async with`, or a rollback would go unseen.
  - `test_a_code_needs_the_same_app_address_and_proof`, parametrized over a wrong `client_id`, `redirect_uri` and `verifier`; and 61 seconds later. `test_a_code_without_redirect_uri_works`.
  - `test_refresh_gives_a_new_pair`: the old access token still works until its hour ends.
  - `test_a_lost_answer_can_be_asked_for_again`: the same refresh token within 60 seconds gives pair 2; pair 1 is refused with the connection alive.
  - `test_a_stolen_refresh_token_ends_the_connection`, parametrized: after 61 seconds; within 60 seconds once pair 1's access token was used; the same once its refresh token was used.
  - `test_two_refreshes_at_once_leave_one_pair` (`asyncio.gather`, separate sessions, with two and with five): everyone gets an answer, exactly one pair works afterwards, the connection lives.
  - `test_use_moves_the_end`: 90 days from now, never past `created_at` + 365 days. A key made by hand keeps its end when it is used.
  - `test_a_code_nobody_fetched_leaves_no_connection`: after 61 seconds the name is free again; after `tidy` it isn't in the list and its row is still there.
  - `test_an_unknown_scope_opens_nothing`: `ApiTokenService.create(scope="ask")` raises `ValueError`; a row that holds `ask` anyway sees only the tools that look, its change is refused at `/mcp` and by the inner request, and its tokens' `scope` is `tetra:read`.
  - `test_the_stricter_one_holds`, parametrized over scope and setting: the token's `scope` and `tools/list` agree.
  - `test_a_new_password_ends_no_connection`.
  - `test_paused_keeps_the_refresh_token`: plugin off for everybody, for the team, team stopped. `Paused`, and the same token works afterwards.
  - `test_ended_with_the_person`: disconnected, removed, moved to another team, cut off by an owner: `by_access` gives `None`, `refresh` raises `InvalidGrant`.
  - `test_tidy`: expired codes after a day, access tokens past their hour, and everything of ended connections are gone; living ones stay.
- [ ] **Step 2:** They fail on import.
- [ ] **Step 3:** Implement. The row's own `token_hash` is the hash of a random value nobody keeps, `prefix` is `""`. Every "once" is `UPDATE … WHERE used_at IS NULL` and goes on only if one row changed. `by_access` finds the row through the token, then `ApiTokenService(session, KIND_MCP).valid(id)`, and notes use at most once a minute as `authenticate` does. The person and team are checked with `ai_app_person`. `tidy` is called by the scheduler loop once when one of `minutes` is minute 17 of an hour (`minutes` and not `tick`, which can skip it), in a `try` of its own with a lazy import, like its neighbours.
  - **Ending survives the refusal.** `session_scope` and `DB_SESSION` roll back when an exception leaves them, so whatever ends a connection is committed inside `Connections` before `InvalidGrant` is raised. `Paused` is decided before the first write.
  - **Two at once.** The `UPDATE` runs with `synchronize_session=False` and is the first write of its session: in SQLite it takes the write lock until the commit, so retries go one after the other. If no row changed, read the token, its pairs and the connection again (`session.refresh`, `populate_existing`) before telling a lost answer from a stolen token. Marking the earlier pair and adding the new one is one transaction. Times from SQLite have no time zone: compare them as `api_tokens._aware` does.
  - **One place for each rule.** `allowed` is the only one that compares scope and setting: `Tokens.scope`, `_who`, `AiAppService.connect` and Task 4's `may` use it. `end_after_use(row, now) -> datetime` holds the rule of 90 and 365 days, and only `by_access` and `redeem` call it.
  - `start` lets the connection end with its code, `redeem` moves the end. `free_name` doesn't count those that ran out, and `start` revokes one of the same name that did. `tidy` revokes connections that never got a token, and deletes only from `ai_app_codes` and `ai_app_tokens`, never from `api_tokens`.
  - `ApiTokenService.create` accepts only `read` and `full`. `_refuse_changes_if_read_only` refuses a change unless `key.scope == "full"`.
- [ ] **Step 4:** Migration: `revision = "0028_ai_app_sign_in"`, `down_revision = "0027_mail_backups"`; `alembic heads` names exactly one afterwards. Guarded by the inspector as `0027` is: the column only if missing, each table with its indexes only if it isn't there, because `create_all` may have made it. `downgrade` drops both tables and the column. Test as `tests/test_backup_models.py` does: up, down and up again from `0027`, with the tables missing and with them there; a key from before gets `client_id = ""`. Run `pytest -q tests -k "alembic or migration"`.
- [ ] **Step 5:** Tests pass. Commit `feat(mcp): connections with codes and tokens of their own`.

### Task 3: The addresses apps talk to

**Files:** create `app/modules/mcp/oauth.py`; modify `app/modules/mcp/{plugin,address}.py`, `app/config.py`, `app/csrf.py`, `.env.example`, `scripts/check-production.sh`, `scripts/install.sh`, `tetra_cli/mcp.py`; test `tests/test_ai_app_oauth.py`.

**Consumes:** `Connections`, `Tokens`, `Paused`, `InvalidGrant`.

**Produces:** `Settings.console_url: str = ""` (trailing slash removed); routes `GET /.well-known/oauth-protected-resource`, `…/oauth-protected-resource/mcp`, `GET /.well-known/oauth-authorization-server`, `POST /oauth/token`, `POST /oauth/revoke`, none in the schema.

- [ ] **Step 1: Failing tests.**
  - `test_what_the_server_says_about_itself`: the exact JSON of both documents. Protected resource: `resource`, `authorization_servers`, `scopes_supported` (two), `bearer_methods_supported: ["header"]`, `resource_name: "Tetra"`. Authorization server: `issuer`, `authorization_endpoint` = `{CONSOLE_URL}/connect`, `token_endpoint`, `revocation_endpoint`, `response_types_supported: ["code"]`, `response_modes_supported: ["query"]`, `grant_types_supported: ["authorization_code", "refresh_token"]`, `code_challenge_methods_supported: ["S256"]`, `token_endpoint_auth_methods_supported: ["none"]`, `revocation_endpoint_auth_methods_supported: ["none"]`, `scopes_supported` (two and `offline_access`), `client_id_metadata_document_supported: true`, `authorization_response_iss_parameter_supported: true`.
  - `test_without_a_console_address_only_keys_work`: all five answer 404, and the 401 of `/mcp` is `Bearer` alone.
  - `test_401_says_where_to_sign_in`: exactly `Bearer resource_metadata="{BASE_URL}/.well-known/oauth-protected-resource/mcp", scope="tetra:read tetra:write"`; with a wrong token also `error="invalid_token"`.
  - `test_token_answers`: form-encoded only; `code`, `code_verifier` and `client_id` are required, `redirect_uri` and `resource` aren't; `access_token`, `token_type: "Bearer"`, `expires_in: 3600`, `refresh_token`, `scope`; `Cache-Control: no-store`. Errors as `{"error", "error_description"}` with 400: `invalid_request`, `unsupported_grant_type`, `invalid_grant`, `invalid_target`. `Paused` is 503 `temporarily_unavailable` with `Retry-After: 300`.
  - `test_a_cross_site_header_does_not_stop_the_token_address`; `/oauth/tokens` isn't exempt.
  - `test_a_reused_code_ends_the_connection_over_http`: the second `POST /oauth/token` is `invalid_grant`, and the access token from the first gets 401 at `/mcp`. The same for an old refresh token.
  - `test_a_change_asks_for_more_scope`: a connection that signed in to only look calls a tool that changes something, while the team allows changes: 403 with `WWW-Authenticate: Bearer error="insufficient_scope", scope="tetra:read tetra:write", resource_metadata="{BASE_URL}/.well-known/oauth-protected-resource/mcp", error_description="This connection may only look."`, and nothing changed. Claude then offers to connect again. Where the team lets AI apps only look it stays a tool error with 200, and keys get what they get today.
  - `test_revoke_always_answers_200` and ends the connection for a known token of that app only.
  - `test_a_connection_works_like_a_key`: `tools/list` and `tools/call`; one that only looks can't change; no token works at `/api/v1`; `Activity` says "through" and the name; one minute limit for the connection.
- [ ] **Step 2:** They fail with 404.
- [ ] **Step 3:** Implement. `EXEMPT_PATHS` in `app/csrf.py`, exact. `_who` in `address.py` asks `Connections.by_access` when the secret starts with `tetra_access_`, else the key as today. The 403 is decided in `address.py` before `MCPServer` runs; `tetra_cli/mcp.py` gets `changes_something(name: str) -> bool` for it. `_ONLY_LOOKS` begins "This AI app may only look." (tests look for `only look`), then says for a key to make a new one, and for one that signed in to connect again and choose that it may make changes; the sentence about the team's setting stays. `console_url` joins the fields of `strip_provider_urls`. `check-production.sh`, inside `if settings.is_production:`: `CONSOLE_URL`, if set, must use https and have a host name. `install.sh`, where it writes `.env`: `[[ -n "$CONSOLE_DOMAIN" ]] && set_env CONSOLE_URL "https://${CONSOLE_DOMAIN}"`.
- [ ] **Step 4:** New tests, `tests/test_ai_apps.py`, `tests/test_plugin_settings.py`, `tests/test_csrf_middleware.py` and `tests/test_mcp.py` pass. `test_every_refused_key_gets_the_same_answer` stays as it is, without `CONSOLE_URL`. Commit `feat(mcp): the addresses AI apps sign in at`.

### Task 4: Asking the person

**Files:** modify `app/api/deps.py`, `app/modules/mcp/{api,service}.py`, `tests/test_plugin_guards.py` (the pattern already covers the routes, check it), the OpenAPI snapshot; test `tests/test_ai_app_approval.py`.

**Consumes:** `describe`, `redirect_allowed`, `Connections.start`, `free_name`.

**Produces:**
- `require_sign_in` in `app/api/deps.py`: depends on `get_current_api_admin` and answers 403 "Sign in to do this." unless `request.state.by_sign_in` is set (`getattr`, default false), so a new kind of key is refused too. Only for `request` and `approve`: `POST /console/ai-apps` goes on accepting API keys, because the CLI makes keys with it.
- `GET /api/v1/console/ai-apps/request` with OAuth's query parameters → `AiAppRequestOut { app, host, goesTo: str | None, local: bool, person: {id, email, team}, name, may: list[Literal["look", "change"]], cancel: str, problem: str | None }`. `goesTo` is the host of the `redirect_uri` whenever it isn't the app's own, so also `localhost`; it comes from the parsed address, never from the text before an `@`.
- `POST /api/v1/console/ai-apps/approve` `{ query: str, personId, name, may: Literal["look", "change"] }` → `{ address }`. `query` is the address's own text, read with `parse_qsl(…, keep_blank_values=True)`, so that a parameter that comes twice is seen. `look` is stored as `read`, `change` as `full`, in one table in `service.py`.
- `AiAppOut.host: str | None`, for connections. `AiAppsOut.signIn: bool`: whether `CONSOLE_URL` is set. Without it `request` and `approve` answer 404. `changes` stays in the answers and the form for keys, because installed copies of the CLI use it.

- [ ] **Step 1: Failing tests.**
  - `test_what_the_screen_needs` for Claude (`goesTo` null), Claude Code (`local` true, `goesTo` "localhost") and an app whose answer goes to another host; without `resource` it works too.
  - `test_what_the_app_asks_for_decides_nothing`: `scope` missing, `tetra:write`, `openid email offline_access` and unknown words give the same screen without `problem`, and the token's `scope` is what the person chose, never `offline_access`.
  - `test_unverified_apps_go_nowhere`: unknown `client_id`, unlisted `redirect_uri`, either of them twice, an app that doesn't answer in time (the `detail` says so). 400 with a `detail` to show and no address in the body.
  - `test_other_mistakes_come_with_a_way_back`: `response_type=token`, missing or `plain` challenge, another `resource`, a `response_mode` other than `query`, another parameter that comes twice. 200 with `problem`, and `cancel` holds `error` (`unsupported_response_type`, `invalid_request`, `invalid_target`), `state` and `iss`.
  - `test_cancel_is_access_denied`; here and in the way back of `problem`, a `redirect_uri` with a query keeps it.
  - `test_approve`: the address has `code`, `state`, `iss`, keeps an existing query, and the code can be redeemed for the chosen scope.
  - `test_approve_checks_everything_again`: a changed `redirect_uri` in the body is refused.
  - `test_only_a_signed_in_person_approves` (an API key can still make a key for an AI app): API key 403, AI app 403, nobody 401; another `personId` 409 "You are signed in as somebody else now. Reload the page."
  - `test_the_team_can_allow_only_looking`: `may` is `["look"]`, approving `change` 409, any other value 422. `test_names`: 60 characters, "Claude 2"; a name that another of the person's AI apps has, key or connection, is 409.
  - `test_without_a_console_address`: `signIn` false, both endpoints 404.
- [ ] **Step 2:** They fail. **Step 3:** Implement; thin handlers, the rules in `service.py`. Activity records `mcp.connect` with the name, "may change" or "only looks", and the host.
- [ ] **Step 4:** Tests pass; `UPDATE_SNAPSHOTS=1` for the OpenAPI snapshot, whose diff holds only these routes, `host` and `signIn`. Commit `feat(mcp): a person says yes to an AI app`.

### Task 5: The screen, and the way back from a provider

**Files:** create `apps/console/src/app/connect/page.tsx`, `apps/console/src/components/connect/connect-app.tsx`, `apps/console/src/contract/ai-app-request.ts`; modify `apps/console/next.config.ts`, `apps/console/src/lib/{sso,leave-for,sign-out}.ts`, `apps/console/src/contract/ai-apps.ts`, `apps/console/src/plugins/mcp/ai-apps-manager.tsx`, `apps/console/src/components/auth/sso-form.tsx`, `apps/console/src/app/auth/login/page.tsx`, both `auth/sso` routes, `apps/console/src/sample/{ai-apps,backend}.ts`; tests beside them.

**Consumes:** Task 4's two endpoints.

- [ ] **Step 1: Failing tests.**
  - `connect-app.test.tsx`: shows app, host, email and team; "Only look" is chosen; "Goes to example.net" only when it does; for a local program "Goes to localhost" and below it the sentence from the spec, word for word; the two sentences on what goes to the company and when it ends; no second choice when `may` is only `look`, with "Your team lets AI apps only look."; nothing is left for before a click, with and without `problem`; Connect sends `personId` as it was shown, the name and the choice, and leaves for the answered address; a 409 for another person shows its text and goes nowhere; Cancel leaves for `cancel`; a refusal stays on the page and can be tried again; `problem` shows the text with "Go back"; "Use another account" ends the session and leads to the sign-in with the same address as `next`.
  - `leave-for.test.ts`: `leaveForApp` reads the address against its own page, then checks it: `javascript:`, `data:` and `http://evil.example/` throw; `https:`, `http://localhost:5` and, on sample data, `/account/ai-apps` go.
  - `sso.test.ts`: `?next=/connect%3Fclient_id%3Dx` comes back there; `//evil.example` leads to `/projects`; the cookie is taken once; cancelled, expired or refused leads to `/auth/login?sso=…&next=…` with the same address, so a password works as the second way.
  - `next-config.test.ts`: `/connect` gets the four headers, from a constant `NOT_IN_A_FRAME` that other pages can use.
  - `connect-page.test.tsx`: without a session it leads to the sign-in with the whole address as `next`; plugin off: "AI apps are switched off for your team."
- [ ] **Step 2:** They fail. **Step 3:** Implement on `AuthPage`. The choices and their words move from `ai-apps-manager.tsx` to one list in `contract/ai-apps.ts`, for the key form and the screen; the screen leaves out any it doesn't know. `signOut(onProblem, to = "/auth/login")` and `backToSignIn(problem, next?)`: without `next` all addresses stay as today. `next.config.ts` gets `headers()` for `/connect`: `Content-Security-Policy: frame-ancestors 'none'`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`. The sample answers both endpoints for the three known apps and leads to its own `/account/ai-apps`.
- [ ] **Step 4:** `pnpm -s typecheck`, `lint` and the touched tests pass. Look at the screen in the browser pane, light, dark and at 375 pixels. Commit `feat(console): a screen that asks before an AI app connects`.

### Task 6: The page, the CLI and the documents

**Files:** modify `apps/console/src/contract/ai-apps.ts`, `apps/console/src/plugins/mcp/ai-apps-manager.tsx` and its test, `apps/console/src/sample/ai-apps.ts`, `tetra_cli/cli.py`, `docs/OPERATIONS.md`, `CLAUDE.md`, `.mcp.json`; `apps/console/playwright.real.config.ts` (`CONSOLE_URL: CONSOLE` in the backend's settings); create `.torsor/architecture/decisions/0028-ai-apps-connect-by-signing-in.md`; test also `apps/console/e2e/quality.spec.ts`, `apps/console/e2e-real/ai-apps.spec.ts`, `tests/test_cli.py`.

**Consumes:** `AiAppOut.host`, `AiAppsOut.signIn`, `/connect`.

- [ ] **Step 1: Failing tests.** With `signIn` false the page is as it is today. With `signIn` true it starts with the address and these steps:
  - Claude: Connectors, Add, Add custom connector, enter the address, Continue, leave what Claude chose for signing in, Add, Connect. In a Team or Enterprise organization an owner adds it, then everybody presses Connect for themselves.
  - ChatGPT on the web: Plugins, the plus button, Add custom MCP server, a name and the address, OAuth, Create as a plugin. Whether you can add one depends on your plan and workspace. After connecting again with other rights, press Refresh there.
  - Claude Code: `claude mcp add --transport http tetra ADDRESS`, then `claude mcp login tetra`.
  - "If an app asks for a client ID or secret, it can't sign in this way. Use a key."

  Read both companies' help pages again before writing these. Then: making a key is under "For apps that can't sign in"; the list shows the host of connections; disconnecting one says "To use it again, connect it again." `tetra mcp keys` prints the host, `tetra mcp disconnect` ends a connection as it does a key. The warning about Team and Enterprise plans is shown with a new key and not in the steps.
- [ ] **Step 2:** They fail. **Step 3:** Implement. `.mcp.json`: `"args": ["mcp"]`, whose folder defaults to the one it starts in. ADR 0028 with the decisions and rejected ways from the spec; ADR 0021's last paragraph points to it. OPERATIONS: `CONSOLE_URL`, pausing, the limits, why only `none` is listed (ChatGPT and Claude choose a method that both sides list, and ChatGPT prefers `private_key_jwt`, which the panel doesn't check). "Nothing has to be set up on the server beyond `BASE_URL`" names `CONSOLE_URL` too.
- [ ] **Step 4:** The real browser suite: `/connect` with `client_id=https://127.0.0.1/app` (refused before anything is asked for, so no network) shows our page and leads nowhere, also after signing in on the way, and its answer has `Content-Security-Policy` and `X-Frame-Options`. The present test in `e2e-real/ai-apps.spec.ts` still makes a key. In `e2e/quality.spec.ts`, `SCREENS` gets `/connect?…` with the full query of a known sample app, or only the refusal would be checked.
- [ ] **Step 5:** The whole check: console and web typecheck, lint and Vitest, the backend suite, `ruff`. GitHub runs the browser suites. Commit `docs(mcp): connecting by signing in`.

## After the merge, each with the owner's yes

1. Add `CONSOLE_URL` to the server's settings and deploy backend and console. From outside: read the three metadata addresses; `POST {BASE_URL}/oauth/token` without a body answers 400 `invalid_request` as JSON; `POST {BASE_URL}/mcp` answers 401 with `resource_metadata`; `{CONSOLE_URL}/connect` leads to the sign-in with `next`.
2. The owner connects Claude, Claude Code and ChatGPT (with an account that may add custom MCP servers), looks at a project with each, and disconnects one.
3. If ChatGPT doesn't connect, first check that `iss` is in the answer, also after Cancel, and equals `issuer` letter for letter.
