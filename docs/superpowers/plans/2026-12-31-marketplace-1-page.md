# Marketplace, step 1: the page. Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Marketplace page in the left menu where a team finds an app among today's templates, reads what it is and installs it.

**Architecture:** What we decide about templates (our names, categories, which belong together, which are popular or can't be offered yet) is one file, `app/catalog/shelf.json`, beside `templates.json`. `app/services/shelf.py` joins the two into apps. Two new endpoints answer the list and one app; the console, the CLI and AI apps read those. Installing stays `POST /apps/install` with a template's `slug`.

**Tech Stack:** FastAPI, Pydantic, Next.js 16, React 19, vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-31-marketplace-design.md`, "The page" and step 1 of "Order".

## Global Constraints

- Branch `marketplace-page` from `origin/main` after step 0 is merged. Its own pull request; merging and deploying each need the owner's yes.
- The plugin's key stays `templates`; its label becomes "Marketplace". When it is off, the page, the endpoints and "+ New" answer as today.
- `GET /apps/catalog` and `POST /apps/install` keep their shape, and every `slug` that can be installed today still can.
- Owners and admins install. Members see the page without "Install".
- Nothing is fetched while the panel runs. No database change.
- Interface text: plain words, sentence case, no em dashes, "account" or "team". Every screen comes from the plugin's manifest; no file outside `src/plugins/` imports a plugin.
- The sample backend answers the same as the real one. Dashboard, CLI and AI tools show the same.
- Not here: settings an app asks for, files it brings, updates, "Tried" and "Checked", new sources, links (steps 2 to 5).

## Review Focus

- An app with several kinds where the recommended one can't be offered: the next one is recommended, and the app stays. (Task 1)
- A template that nobody has put on the shelf: a test fails and names it, the panel still starts. (Task 1)
- Search with accents, capitals, or two words in another order ("press word"): found. (Task 3)
- An old address `/new/template?project=x&env=y`, and "+ New service": the marketplace with the project already chosen, kept through search, category and the app's page. (Task 4)
- An app that opens a port of the server: its page says which, before "Install". (Task 2)

---

### Task 1: The shelf

**Files:**
- Create: `app/catalog/shelf.json`, `app/services/shelf.py`, `tests/test_shelf.py`
- Modify: `app/catalog/templates.json` (ports only), `app/modules/apps/service.py` (`list_catalog`, `install_for_tenant`), `tests/test_compose_guard_real.py`

**Interfaces:**
- Produces:
  - `class Kind(BaseModel): slug: str; label: str; recommended: bool`
  - `class ShelfApp(BaseModel): id: str; name: str; description: str; category: str; tags: list[str]; logo: str; popular: bool; kinds: list[Kind]`
  - `CATEGORIES: tuple[str, ...]`, `shelf() -> tuple[ShelfApp, ...]` (cached, by name), `find(id: str) -> ShelfApp | None`, `not_yet() -> dict[str, str]` (slug to reason)

`shelf.json`:

```json
{
  "categories": ["Websites", "Shops", "AI", "Automation", "Files and media", "Notes and office", "Chat and email", "Analytics", "Monitoring", "Developer tools", "Databases and search", "Sign-in and security", "Business", "Home and games"],
  "apps": {
    "wordpress": {"name": "WordPress", "category": "Websites", "popular": true,
      "kinds": {"wordpress-with-mariadb": "With MariaDB", "wordpress-with-mysql": "With MySQL", "wordpress-without-database": "Without a database"}}
  },
  "not_yet": {"bugsink": "It asks for settings that the panel can't take yet."}
}
```

The first kind is the recommended one. An app of one template has no `kinds` and its key is the template's slug. `not_yet` holds the 34 of `tests/test_compose_guard_real.py`, with one of two reasons: "It asks for settings that the panel can't take yet." and "It has to be rewritten for this panel first."

- [ ] **Step 1: Write the failing tests** in `tests/test_shelf.py`:
  - `test_every_offered_template_is_on_the_shelf_once`: the slugs of all kinds, `not_yet` and `refused_templates()` together are exactly the slugs of `load_catalog()`, and none is there twice.
  - `test_wordpress_is_one_app`: `find("wordpress").name == "WordPress"`, labels `["With MariaDB", "With MySQL", "Without a database"]`, only the first recommended.
  - `test_when_the_recommended_kind_cannot_be_offered_the_next_is` (with a shelf made in the test).
  - `test_categories_are_ours`: every app's category is in `CATEGORIES`, there are 14, and none is empty.
  - `test_names_are_written_as_their_makers_do`: no name equals its slug unless it is in a short list in the test (`n8n`, `ntfy`, …), and none has a dash that comes from the slug.
  - `test_what_cannot_be_offered_yet_is_refused_with_its_reason`: installing `bugsink` answers 422 with the reason above; `/apps/catalog` doesn't list it.
- [ ] **Step 2: Run them to see them fail.** `pytest tests/test_shelf.py -q`, expected: no module `app.services.shelf`.
- [ ] **Step 3: Write `shelf.json` and `shelf.py`.** The names and categories are looked at one by one. `productivity` has 66 templates, which go to at least five categories.
- [ ] **Step 4:** `tests/test_compose_guard_real.py` takes its list from `not_yet()` instead of its own two sets.
- [ ] **Step 5: The templates that publish ports of the server** (about 20) are looked at one by one. A port that only repeats the web address goes out of `templates.json`, because the router opens it. One that the app needs (Git over SSH, a game) stays. `test_ports_of_the_server_are_known` holds the list of those that stay, so that a new one is a decision.
- [ ] **Step 6: Run.** `pytest tests/test_shelf.py tests/test_compose_guard.py tests/test_compose_guard_real.py tests/test_app_catalog.py tests/test_apps_api.py -q`, expected: PASS.
- [ ] **Step 7: Commit**: `feat(marketplace): templates that belong together are one app`

### Task 2: The two endpoints

**Files:**
- Modify: `app/modules/apps/api.py`, `schemas.py`, `service.py`, `plugin.py`; `app/plugins.py` (`MENU_ALLOWED` gets `templates`)
- Test: `tests/test_marketplace_api.py`; `tests/test_plugin_guards.py`; snapshots of OpenAPI and manifests

**Interfaces:**
- Consumes: Task 1's `shelf()`, `find()`, `CATEGORIES`.
- Produces:
  - `GET /api/v1/apps/marketplace` → `{"categories": [str], "apps": [{"id", "name", "description", "category", "tags", "logo", "popular"}]}`
  - `GET /api/v1/apps/marketplace/{id}` → the same fields plus `documentation`, `source` ("Coolify, Apache 2.0"), `kinds: [{"slug", "label", "recommended", "parts": [{"name", "image", "version"}], "memory_mb", "ports": [int]}]`
  - Menu item `Item("templates.marketplace", "Marketplace", 15)`, so the page is `/marketplace`

`version` is the tag of the image; `latest` or none gives `""`, and the page says "Newest when installed". `memory_mb` is the plan's share for an app times the number of parts that stay up, because each part gets the whole share today. `ports` are the published ports of the server. `documentation` loses `utm_source`.

- [ ] **Step 1: Write the failing tests**: the list has no Compose text and is smaller than 150 KB; `wordpress` has three kinds, the first with a database part; `gitea`'s ports are named; an unknown id is 404 "This app isn't in the marketplace."; both answer 404 `plugin_disabled` when the plugin is off; a member may read both.
- [ ] **Step 2: Run them to see them fail.** Expected: 404 for all.
- [ ] **Step 3: Implement**; sort the routes in `tests/test_plugin_guards.py`; `UPDATE_SNAPSHOTS=1 pytest tests/test_openapi_snapshot.py tests/test_plugin_manifests.py`, and read the difference: only the two new endpoints and the menu item.
- [ ] **Step 4: Run** the files of tasks 1 and 2, expected: PASS.
- [ ] **Step 5: Commit**: `feat(marketplace): the list of apps and one app over the API`

### Task 3: The page in the console

**Files:**
- Create: `apps/console/src/plugins/templates/marketplace.tsx` (server: list or one app), `app-shelf.tsx` (search, categories, cards), `app-page.tsx`, `install-form.tsx` (moved from `template-picker.tsx`), `search.ts`, and their tests
- Modify: `apps/console/src/plugins/templates/index.ts`, `src/contract/templates.ts`, `src/sample/templates.ts`, `src/sample/backend.ts`
- Delete: `template-picker.tsx`

**Interfaces:**
- Consumes: Task 2's answers as `MarketplaceList`, `MarketplaceApp`, `MarketplaceKind` in `src/contract/templates.ts`.
- Produces: `screens.menu["templates.marketplace"]`; `search(apps, words, category): MarketplaceEntry[]`; addresses `/marketplace?search=&category=&app=&project=&env=`.

```
Marketplace
[ Search 230 apps                                 ]
All  Websites  Shops  AI  Automation  Files and media ...

Popular
[logo] WordPress   [logo] n8n   [logo] Nextcloud
All apps
[logo] ...
```

An app's page:

```
< Marketplace
[logo] WordPress                                   Websites
The most used way to make a website or a blog.
Documentation

( ) With MariaDB, recommended   ( ) With MySQL   ( ) Without a database
Parts        WordPress 6.8, MariaDB 11
Memory       up to 1 GB for all parts
Opens        nothing on the server besides its address
From         Coolify, Apache 2.0

Project [ ]  Environment [ ]  Name [ ]  Address (optional) [ ]      [ Install ]
```

- [ ] **Step 1: Write the failing tests**: search finds by name, tag and description, without accents and in any order of words; a category narrows it and "All" brings it back; the address keeps both, so Back returns to the same list; Popular is shown only without search and category; the kinds are radio buttons and change parts, memory and ports; a member sees "Ask an owner or admin of your team to install it." and no form; the six tests of `new-from-template.test.tsx` hold for the new form, with `slug` of the chosen kind; an id that isn't there says "This app isn't in the marketplace." with a link back.
- [ ] **Step 2: Run them to see them fail.** `pnpm -s vitest run src/plugins/templates`
- [ ] **Step 3: Implement.** Cards render at most 60 at a time with "Show more", so that a phone stays quick when step 3 adds hundreds.
- [ ] **Step 4:** The sample gets three kinds of WordPress, one app with a port, and three popular ones; `backend.test.ts` checks both endpoints.
- [ ] **Step 5: Run** `pnpm console:check`, expected: PASS.
- [ ] **Step 6: Commit**: `feat(console): the marketplace has a page of its own`

### Task 4: Old ways lead here

**Files:**
- Modify: `apps/console/src/plugins/templates/new-from-template.tsx`, `src/lib/moved.ts` and its test, `app/modules/apps/plugin.py` (label "App from the marketplace"), `e2e/databases.spec.ts:60`, `e2e-real/old-addresses.spec.ts:12`, `src/plugins/core/overview-screen.test.tsx`
- Create: `apps/console/e2e/marketplace.spec.ts`; `/marketplace` and `/marketplace?app=wordpress` in `e2e/quality.spec.ts`

**Interfaces:**
- Consumes: Task 3's addresses.
- Produces: `/new/template?project=x&env=y` redirects to `/marketplace?project=x&env=y`; `/apps` moves to `/marketplace`.

- [ ] **Step 1: Write the failing tests** for both redirects, and a browser test: from a project "+ New service", search "word", open WordPress, install, land on that project's Overview. By keyboard alone, and at 375 px width without sideways scrolling.
- [ ] **Step 2: Run them to see them fail**, then implement and run again: `pnpm console:check` and `pnpm --dir apps/console test:e2e`.
- [ ] **Step 3: Commit**: `feat(console): a new app from the marketplace keeps its project`

### Task 5: CLI, AI apps, documentation

**Files:**
- Modify: `tetra_cli/client.py`, `tetra_cli/commands/apps.py`, `tetra_cli/tools/` (the file of apps), `tests/test_cli*.py` and the MCP tests, `CLAUDE.md`, `docs/OPERATIONS.md`, `docs/architecture/roadmap.md`, `apps/console/README.md`

**Interfaces:**
- Consumes: Task 2's endpoints.
- Produces: `tetra apps search [WORDS] [--category NAME]`, `tetra apps show ID`; AI tools `search_marketplace(words, category)` and `show_marketplace_app(id)`, both reading only. `tetra apps catalog` keeps working.

- [ ] **Step 1: Write the failing tests** with `httpx.MockTransport`: `search blog` prints id, name and category; `show wordpress` prints the kinds with their slugs, parts, memory and ports; both tools are there without `--allow-writes`, and the id goes into the address encoded.
- [ ] **Step 2: Run, implement, run.** `pytest tests -q -k "cli or mcp"`, expected: PASS.
- [ ] **Step 3: The whole suite**, `ruff check .`, `pnpm console:check`, `test:real`. Look at the page in the sample console, light and dark, wide and on a phone.
- [ ] **Step 4: Commit**: `feat(marketplace): the CLI and AI apps can look through it`

Then one independent review of the branch, its findings mended, and the pull request.
