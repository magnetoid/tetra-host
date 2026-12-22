# Stage 4e: File storage, AI access and Add-ons

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps are test first: write the named tests, watch them fail, implement, watch them pass, commit.

**Goal:** In `apps/console`, a project's file storage and AI keys are made with "+ New", shown on Overview and managed in the project's Settings, and the team's Cloudflare add-ons are in Settings, Add-ons. None of the three sends people to the classic dashboard any more.

**Architecture:** The backend endpoints exist, but for the team only: `/storage/*` (Cloudflare R2 buckets), `/ai/*` (OpenRouter keys with a spending limit) and `/cloudflare/*` (plans and services on a zone). Buckets and keys are `TenantResource` rows. They get an optional project, the way cron jobs and uptime checks did in stage 4d (`app/services/project_links.py`): rows made before keep none and are offered with "Move here" and in team Settings. The console reads new project endpoints under `/api/v1/console/projects/{slug}/`, mounted by the plugins themselves (`api.py`, as `uptime` and `jobs` do). Add-ons stay a team matter and use the existing endpoints.

**Tech Stack:** FastAPI, async SQLAlchemy, Next.js 16, React 19, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-15-project-first-console-design.md`: "Where today's pages go" (Storage, AI: "+ New" to create, Settings to manage; Marketplace: Settings, Add-ons) and "Order of work" item 4.

**Builds on:** PR #55 (`console-uptime-cron`): `project_links`, migration `0014`. This branch starts from it; once #55 is merged, merge `main` in.

## Global Constraints

- Every new query is limited to the team; another team gets 404, with a test.
- Writes need an owner or admin (`require_team_manager`); members read. Each write is recorded with `app/services/audit.py` `record()`: targets are names, never keys or S3 secrets.
- S3 credentials and AI keys are shown once, with `ShownOnce`, and never again, in no list and in no activity entry.
- Deleting a bucket asks for its name and says its files go with it. Revoking a key says apps using it stop getting answers.
- Switching AI off stops new keys; existing keys keep working and costing money (spec, "When off"), and the switch says so.
- New columns in an Alembic migration (`0015`). Every new `/api/v1` route is sorted in `tests/test_plugin_guards.py`; after manifest changes run `UPDATE_SNAPSHOTS=1 pytest tests/test_plugin_manifests.py tests/test_openapi_snapshot.py`.
- No file outside `apps/console/src/plugins/` imports a plugin, and no plugin imports another. The sample backend answers every new endpoint the same way.
- Every new dashboard action has a `tetra` command (`--project` on `storage` and `ai keys`, plus `move`).
- Interface text: plain words, sentence case, no em dashes.
- No push to a server, no provider calls in tests. Only one `pytest` at a time.

## Review Focus

1. Storage or AI isn't configured on the platform (no R2 or OpenRouter credentials): the screens say so in a sentence, and "+ New" doesn't offer what can't be made.
2. The provider refuses or is down: the bucket or key isn't recorded as made, and the screen shows the reason.
3. A project is deleted: its buckets and keys keep working, in no project, and stay listed in team Settings.
4. A member opens these screens: they see buckets, keys and limits, but no button that would be refused.
5. AI switched off with keys in use: the keys stay in their projects and keep working; the switch's text says so.

## Tasks

### 1. Buckets and keys can belong to a project
Migration `0015_resource_projects`: nullable, indexed `project_id` on `tenant_resources`. `project_links.unlink_project` also clears it for buckets and keys. `StorageService.provision_bucket_for_tenant` and `AiResellerService.provision_key_for_tenant` take `project_id`. The classic `POST /storage/buckets` and `POST /ai/keys` take an optional `project` (address) and the lists return it, as `/jobs` does.
Tests `tests/test_resource_projects.py`: a bucket and a key made into a project carry it; another team's project address is 404; deleting the project leaves them in none.

### 2. File storage in a project
`app/modules/reseller/storage_api.py`, mounted by the `storage` plugin: `GET /console/projects/{slug}/storage` (buckets with size and files when R2 tells them, `unlinked`, `configured`), `POST` (name; answers the S3 credentials once), `DELETE …/{name}?confirm=`, `POST …/{name}/move`, `GET …/cards/storage` (buckets, files, size). Manifest: add `project_settings` `storage.storage` "File storage", and `team_settings` `storage.storage` for buckets of no project.
Tests `tests/test_console_storage.py`: list, create (credentials once, not in the activity log), refusal without the typed name, move here, card, member gets 403 on writes, not configured.

### 3. AI access in a project
`app/modules/reseller/ai_api.py`, mounted by the `ai` plugin: `GET /console/projects/{slug}/ai-access` (keys with label, monthly limit, used this month, disabled; `unlinked`; `configured`), `POST` (label, monthly limit; answers the key once), `PATCH …/{hash}` (limit, disabled), `DELETE …/{hash}`, `POST …/{hash}/move`. Manifest: `team_settings` `ai.ai-access` for keys of no project.
Tests `tests/test_console_ai.py`: the same cases as task 2, plus a limit below what was used is refused in a sentence.

### 4. Console: File storage
`src/plugins/storage/`: the "+ New" form (project and name), the project setting (list, delete with typed name, Move here), the Overview card, the team Settings list (with the shared `MoveToProject`). Credentials with `ShownOnce`, including the S3 endpoint.
Tests `storage.test.tsx` on sample data.

### 5. Console: AI access
`src/plugins/ai/`: the "+ New" form (project, label, monthly limit), the project setting (keys with use against limit as a `Meter`, change the limit, pause, revoke, Move here), the team Settings list. The key with `ShownOnce` and how to use it (base address, model list link).
Tests `ai-access.test.tsx`.

### 6. Console: Add-ons
`src/plugins/addons/`: Settings, Add-ons lists the team's Cloudflare zones with their plan and active services, offers the plans and services that `/cloudflare/services` and `/cloudflare/zones/{id}/plans` list, and activates one after a confirmation that names its price. Changes of plan ask first and say what is billed.
Tests `addons.test.tsx`.

### 7. Sample backend, CLI, checks
`src/sample/`: buckets, keys and zones with services, answering every endpoint above. `tetra storage list|create --project`, `tetra storage move`, `tetra ai keys --project`, `tetra ai provision --project`, `tetra ai move`. Run `pytest`, `ruff check .`, `pnpm console:check` and `pnpm --dir apps/console test:real`, and look at each screen in the browser on sample data.
