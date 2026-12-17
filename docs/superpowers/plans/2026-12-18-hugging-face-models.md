# Hugging Face models

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (or superpowers:subagent-driven-development) to implement this plan task-by-task. Steps are test first: write the named tests, watch them fail, implement, watch them pass, commit.

**Goal:** A platform admin starts a text model from Hugging Face's Inference Catalog on a rented Inference Endpoint in the US, gives an app a key and an address for it, and the cost can't run past a monthly limit.

**Architecture:** A new plugin `huggingface` (audience `platform_admin`) with a thin client in `app/services/huggingface.py`, rules in `app/modules/huggingface/`, three tables, a minute tick in the existing scheduler for cost and limits, and a gateway in OpenAI's format that holds the only copy of the Hugging Face token. The console gets the plugin's screens and the sample backend the same endpoints. `tetra models` mirrors the dashboard. MCP only reads.

**Tech Stack:** FastAPI, async SQLAlchemy, Alembic, httpx (streaming), Next.js 16, React 19, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-16-hugging-face-models-design.md` (approved on 2026-12-18, models in the US).

## Global Constraints

- Platform admins only: every route has `Depends(require_platform_admin)` and the plugin guard `require_plugin("huggingface", level="platform")`. A team admin gets 403 and sees no item of the plugin.
- Models belong to the platform's team (`admin.tenant_id`) and to an environment of one of its projects. Queries are limited to that team.
- The Hugging Face token is read from settings in `app/services/huggingface.py` and nowhere else. It never appears in an answer, a log, an error, the audit log or a test snapshot. Every `ProviderAPIError` text from this client passes `scrub()`.
- Endpoints at Hugging Face whose name the panel didn't store are never read, paused or deleted.
- Every change at Hugging Face is refused with 403 "Provider actions are switched off." while `ENABLE_PROVIDER_ACTIONS=false`, as for other providers.
- Only one machine per model: `minReplica 0`, `maxReplica 1`, sleep after 15 minutes (`scaleToZeroTimeout 15`). US regions only.
- The gateway forwards no header or cookie of the caller except `content-type` and `accept`, refuses bodies over 1 MiB with 413, and doesn't store or log prompts or answers.
- New tables in Alembic migration `0013_hosted_models`, not in the startup ALTERs.
- Every new `/api/v1` route is sorted in `tests/test_plugin_guards.py`; run `UPDATE_SNAPSHOTS=1 pytest tests/test_plugin_manifests.py tests/test_openapi_snapshot.py` after the manifest and routes exist.
- No file outside `apps/console/src/plugins/` imports the plugin. Nothing is imported from `apps/web`.
- Interface text: plain words, sentence case, no em dashes. Prices in US dollars with two decimals.
- No push, deploy, server change or paid call by the implementer. The trial in Task 1 is run by the owner.
- Only one `pytest` at a time.

## Review Focus

1. Hugging Face is slow or down during the minute tick: the last known state keeps counting, the tick never stops, and the screens show "Last checked at …".
2. Two requests at the gateway while the model is asleep: both get 503 with `Retry-After: 60`, and the panel doesn't start a second machine.
3. A model reaches its limit while a streamed answer is running: that answer finishes, the next request gets 402.
4. A month ends while a model is paused for its limit: it stays paused until a person resumes it; resuming works without raising the limit.
5. Deleting fails at Hugging Face: the model stays listed as "Couldn't delete" with the reason, and a second Delete tries again.

## Before anything else: the trial

### 1. A trial script the owner runs
Create `scripts/huggingface_trial.py` (standard library plus httpx, no import from `app`). It reads `HUGGINGFACE_TOKEN` and `HUGGINGFACE_NAMESPACE` from the environment, never prints the token, and with `--yes`:
1. reads the catalog (`GET https://endpoints.huggingface.co/api/v1/catalog/list`) and the price list, and picks the cheapest text model on a US machine (with `--gpu`, the cheapest on a graphics card), printing model, machine and price per hour; without `--yes` it stops here and spends nothing;
2. creates an endpoint `tetra-trial-<6 random letters>` with `minReplica 0`, `maxReplica 1`, `scaleToZeroTimeout 15`, access mode `private`; if refused, tries `authenticated`, and records which was accepted;
3. waits up to 20 minutes for `running`, then sends one chat request with the token and one without, and records both status codes;
4. deletes the endpoint in a `finally`, also on Ctrl-C, and prints "Deleted. Check https://endpoints.huggingface.co that nothing is left.";
5. writes `trial-result.json` with: catalog fields used, the create body that was accepted, the access mode, the two status codes, whether scaling was accepted at creation, the endpoint's URL form and the state names seen. No token, no answer text.

Tests `tests/test_huggingface_trial.py` with `httpx.MockTransport`: `test_without_yes_nothing_is_created`, `test_endpoint_is_deleted_when_waiting_fails`, `test_endpoint_is_deleted_on_interrupt`, `test_token_is_not_in_output_or_result`, `test_falls_back_to_authenticated`.
`docs/OPERATIONS.md` gets a section "Trying Hugging Face" with the owner's three steps from the spec and the command:

```bash
HUGGINGFACE_TOKEN=… HUGGINGFACE_NAMESPACE=… .venv/bin/python scripts/huggingface_trial.py --yes
```

**Stop here.** The owner runs it (expected cost under $1) and gives back `trial-result.json`. If no mode refused the call without a token, stop and ask the owner. Otherwise write the accepted body, mode and state names into the spec under "Found in the trial", and go on. Tasks 2 to 10 use those values; where they differ from this plan, the trial wins and a `Ruling:` line says so.

## Backend

### 2. The client
Settings: `huggingface_token: str = ""`, `huggingface_namespace: str = ""`, `huggingface_monthly_limit_usd: float = 50.0`, in `.env.example` with one line each, and `huggingface_api_base` (Hugging Face's address, changed only by tests).
Create `app/services/huggingface.py`, every call through `request_json(service="huggingface", …)`:
- `class HuggingFaceClient(http: httpx.AsyncClient, settings: Settings)`; `configured: bool` (token and namespace set).
- `async def catalog() -> list[CatalogModel]`: text models only, cached 10 minutes. `CatalogModel`: `id`, `repository`, `label`, `machine`, `region`, `price_per_hour: float`, `available: bool`. Regions outside the US are dropped.
- `async def create(name: str, model: CatalogModel) -> Endpoint`, `get(name) -> Endpoint`, `pause(name)`, `resume(name)`, `delete(name)`, `logs(name, tail: int = 200) -> str`.
- `Endpoint`: `name`, `state` (Hugging Face's word), `url: str | None`, `message: str`.
- `def scrub(text: str) -> str` removes the token; `ProviderAPIError` messages raised here are scrubbed.
- `async def forward(name: str, path: str, body: bytes, accept: str) -> httpx.Response` opens a streamed request to the endpoint's URL with the token; the caller closes it.
Tests `tests/test_huggingface_client.py` (MockTransport): `test_catalog_keeps_us_text_models`, `test_create_sends_one_machine_and_sleep`, `test_token_not_in_error`, `test_unconfigured_client_refuses_with_setup_message`, `test_forward_adds_token_and_drops_caller_headers`.

### 3. Tables and the plugin
Migration `0013_hosted_models` and models in `app/models/hosted_model.py`, re-exported from `app/models/__init__.py`:
- `HostedModel` (`hosted_models`): `id` (uuid), `tenant_id`, `environment_id` (both `String(36)`, indexed), `name` (`String(63)`, shown), `endpoint_name` (`String(32)`, unique, `tetra-` + 10 hex), `repository`, `catalog_id`, `machine`, `region`, `price_per_hour` (`Float`), `monthly_limit_usd` (`Float`), `state` (`starting|running|asleep|paused|failed|deleting`), `paused_for_limit` (`Boolean`), `message` (`Text`), `url`, `last_checked_at`, `created_at`, `updated_at`.
- `HostedModelKey` (`hosted_model_keys`): `id`, `model_id` (indexed), `name` (`String(63)`), `key_hash` (`String(64)`, unique, sha256 hex), `prefix` (first 12 characters, shown), `created_at`, `revoked_at` (nullable).
- `HostedModelMonth` (`hosted_model_months`): `model_id`, `month` (`"YYYY-MM"`), primary key on both; `cost_usd` (`Float`), `warned_at` (nullable).
Create `app/modules/huggingface/plugin.py`: `PluginMeta("huggingface", "Hugging Face", "AI models from Hugging Face on rented machines", audience="platform_admin", pauses="Requests to models are refused, and running models fall asleep within 15 minutes.", contributes=Contributes(project_tabs=(Item("huggingface.models", "Models", 60, roles=(ROLE_PLATFORM_ADMIN,)),), overview_cards=(Item("huggingface.models", "Models", 60, roles=(ROLE_PLATFORM_ADMIN,)),), new_items=(Item("huggingface.model", "Hugging Face model", 70, "A text model on a rented machine", roles=(ROLE_PLATFORM_ADMIN,)),)))`. Add it to `load_plugins()` after `ai`.
Tests `tests/test_huggingface_models.py`: `test_migration_creates_the_tables` (upgrade on an empty database), `test_items_are_for_platform_admins_only` (a team admin's capabilities don't list them).

### 4. Starting, pausing, deleting
Create `app/modules/huggingface/service.py`, `class HostedModelsService(session, client)`:
- `async def create(admin, *, environment_id: str, catalog_id: str, name: str, monthly_limit_usd: float) -> HostedModel`: environment via `placement_environment` (must exist in the admin's team), limit between 1 and the overall limit, machine must be `available`; stores the row as `starting`, then calls `client.create`. When Hugging Face refuses, the row goes, and the error is shown.
- `pause(admin, id)`, `resume(admin, id)` (402 "This model has reached its limit for this month. Raise the limit to resume it." while `cost_usd >= monthly_limit_usd` in the current month), `delete(admin, id)` (state `deleting`; on failure `message` holds the reason and the row stays), `set_limit(admin, id, usd)`, `logs(admin, id)`.
- `async def list(admin, *, project_id: str | None) -> list[ModelView]`; `ModelView` adds `cost_this_month`, `limit_used` (0..1+), `hours_left_at_price`.
Audit: `model.start|pause|resume|delete|limit`, target the model's name, details machine and limit. Never a key.
Routes `app/modules/huggingface/routes.py` under `/api/v1/models`: `GET /catalog`, `GET ""` (`?project=`), `POST ""`, `GET /{id}`, `POST /{id}/pause|resume`, `PATCH /{id}` (limit), `DELETE /{id}`, `GET /{id}/logs`. Contracts in `app/modules/huggingface/schemas.py`.
Tests `tests/test_huggingface_service.py`: `test_start_stores_and_creates`, `test_refused_start_leaves_no_row`, `test_team_admin_gets_403`, `test_environment_of_another_team_is_404`, `test_provider_actions_off_refuses_changes`, `test_delete_failure_keeps_the_model_with_reason`, `test_resume_over_limit_is_402`, `test_untouched_endpoint_names` (an endpoint at the stand-in that the panel didn't create is never called), `test_audit_has_no_key`.

### 5. Counting and limits
Create `app/modules/huggingface/costs.py`: `async def tick(now: datetime, client) -> None`, called from `scheduler_loop` beside the backups (own `try`, never stops the loop), only when the plugin is on at platform level.
For each model not deleted: `client.get` updates `state`, `url`, `message`, `last_checked_at`; if it fails, the last state stays. When the state is `starting` or `running`, add `price_per_hour / 60` to this month's row. States map: `pending|initializing|updating → starting`, `running → running`, `scaledToZero → asleep`, `paused → paused`, `failed → failed` (the trial's state names win).
At 80% of a model's limit, or of the overall limit, set `warned_at` once and `NotificationService.dispatch(tenant_id, "model.limit_warning", {model, cost, limit})`. At 100% of either: `client.pause`, `paused_for_limit = True`, `dispatch(…, "model.limit_reached", …)`. Add both events to `KNOWN_EVENTS`.
A new month starts a new row; a model paused for its limit stays paused, and `resume` then works.
Tests `tests/test_huggingface_costs.py`: `test_running_minute_is_counted`, `test_asleep_minute_is_free`, `test_provider_down_keeps_counting_last_state`, `test_warning_once_at_80`, `test_pause_at_100`, `test_overall_limit_pauses_all`, `test_new_month_keeps_pause_but_allows_resume`, `test_tick_error_does_not_stop_the_scheduler`, `test_plugin_off_skips_the_tick`.

### 6. Keys and the gateway
In `service.py`: `async def make_key(admin, id, name) -> tuple[HostedModelKey, str]` returns the key once, `tetra_hf_` + `secrets.token_urlsafe(32)`, stored as sha256. `revoke_key(admin, id, key_id)`. `async def use_in_app(admin, id, app_project: str) -> None`: makes a key named after the app and writes `OPENAI_API_KEY` (secret) and `OPENAI_BASE_URL` = `{base_url}/api/v1/models/{id}/v1` with `DeploysService.set_env_for_tenant`. Audit `model.key|key_revoke|use_in_app` with the key's name.
Routes: `GET|POST /models/{id}/keys`, `DELETE /models/{id}/keys/{key_id}`, `POST /models/{id}/use` (`{"app": "<project>"}`).
Create `app/modules/huggingface/gateway.py`, its own router without session auth, still behind the plugin guard: `POST /api/v1/models/{id}/v1/chat/completions`, `POST …/v1/completions`, `GET …/v1/models`. `Authorization: Bearer <key>` must match an unrevoked key of this model (constant-time compare of hashes), else 401 in OpenAI's error format. Paused: 402 if for the limit, else 409 "This model is paused.". Asleep or starting: forward once (this wakes it); if Hugging Face answers 502/503, answer 503 "The model is waking up. Try again in a minute." with `Retry-After: 60`. Streamed answers pass through as they come. Body over 1 MiB: 413. Rate limit with the existing `app.state.rate_limiter`, 60 requests a minute per key.
Tests `tests/test_huggingface_gateway.py`: `test_wrong_key_is_401`, `test_revoked_key_is_401_and_other_keys_work`, `test_paused_for_limit_is_402_and_not_forwarded`, `test_asleep_answers_503_with_retry_after`, `test_stream_passes_through`, `test_caller_headers_and_cookies_not_forwarded`, `test_big_body_is_413`, `test_two_requests_while_asleep_both_503` (one forward per request, no new machine asked for), `test_limit_reached_mid_stream_finishes_answer` (the next request gets 402), `test_token_not_in_any_answer` (all of the above with the token searched in bodies and headers), `test_prompt_not_logged` (caplog), `test_use_in_app_writes_two_variables`.

### 7. CLI and MCP
`tetra_cli/client.py` and `cli.py`: `tetra models search [text]`, `list [--project]`, `start <catalog-id> --env <id> --name <name> --limit <usd>` (prints the price per hour and asks unless `--yes`), `pause|resume|rm <id>`, `limit <id> <usd>`, `key <id> <name>` (prints the key once), `keys <id>`, `use <id> <app>`, `logs <id>`.
`tetra_cli/mcp.py`: read tools `list_models` and `get_model` only.
Tests in `tests/test_cli.py` and `tests/test_mcp.py`: each command's request, `test_start_asks_before_spending`, `test_mcp_has_no_model_writes`.

## Console

### 8. Sample data
`apps/console/src/sample/models.ts` and `backend.ts` answer the same endpoints as Tasks 4 and 6 (not the gateway), with three catalog models (one unavailable), one running model with cost at 85% of its limit and one paused for its limit. Change both halves together (CLAUDE.md).
Tests in `apps/console/src/sample/backend.test.ts`: list, start, pause, limit 402, a team admin gets 403.

### 9. Screens
`apps/console/src/plugins/huggingface/`: `index.ts` registers `project_tabs["huggingface.models"]`, `overview_cards["huggingface.models"]` and `new_items["huggingface.model"]`.
- New model: choose the project and environment, then search the catalog; each row shows machine, "United States" and price per hour; an unavailable machine says "Not available to this account. Ask Hugging Face for quota."; the limit field is required and shows "About N hours a month"; the button reads "Start model, $X.XX per hour".
- Models tab: state, "Last checked at …", cost this month against the limit with a bar (warning colour from 80%), address, keys (make, shown once with Copy, revoke), "Use in an app" (asks, then says "Deploy the app again so it gets the new variables."), a box to try the model (one prompt, answer shown, through the gateway with a key made for the console and revoked afterwards), log, Pause, Resume, Delete (asks).
- Overview card: state and cost against limit.
- Without a token: "Set HUGGINGFACE_TOKEN and HUGGINGFACE_NAMESPACE on the server to start models." and nothing else.
Tests `screens.test.tsx`: the price is on the start button, the limit is required, the key is shown once, a paused-for-limit model explains how to resume, the token message without settings.
`pnpm console:check` passes.

### 10. The whole way through
`apps/console/e2e/models.spec.ts` on sample data: start a model, try it, make a key, pause, delete. `apps/console/e2e-real/models.spec.ts` against the backend with a Hugging Face stand-in (a small FastAPI app in `apps/console/e2e-real/fake-huggingface.py`, set by `HUGGINGFACE_API_BASE`, a setting that only tests change): the same steps, and the gateway answers the try box.
`docs/OPERATIONS.md`: what the plugin costs, the two limits, how to raise one, and what to do with a model stuck in "Couldn't delete".
Then the full backend suite, `ruff check .`, `pnpm console:check` and `pnpm --dir apps/console test:real`.

## Before it goes live

- The second trial from the spec, with a model on a graphics card (about $1), run by the owner with the same script and `--gpu`.
- The owner adds a way to pay and the token on the server, then switches the plugin on in the plugin manager.
- The panel is deployed backend first; the consoles after.

## Not in this plan

Customer teams and charging them, models outside the catalog or behind a licence, images and speech, models in the EU, more than one machine per model.
