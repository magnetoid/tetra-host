# Stage 4a: Domains and DNS

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps are test first: write the named tests, watch them fail, implement, watch them pass, commit.

**Goal:** Domains, its DNS records and a project's own addresses work in `apps/console` on real data, and a connected domain opens its app without a new deployment.

**Architecture:** The screens use the endpoints that exist (`/domains`, `/domains/overview`, `/dns`). What is missing comes first in the backend: a record of who changed what, a route for custom addresses that doesn't touch the app, and an honest state for each address. A domain's page gets its tabs from a new fixed place, `domain_tabs`, so that Mail can add its own tab in stage 4b.

**Tech Stack:** FastAPI, async SQLAlchemy, Alembic, caddy-docker-proxy, Next.js 16, React 19, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-15-project-first-console-design.md`, "Order of work" item 4.

## Stage 4 in parts

Each part is a pull request that can go live by itself. Until then its screens stay reachable under `/classic`.

| Part | Screens | Why here |
|---|---|---|
| **4a** | Domains, DNS, a project's Domains tab | The only main menu item that still leads to the classic dashboard, and the base for Mail |
| 4b | Mail | Already in use. Needs the domain page from 4a |
| 4c | Databases and backups, Templates | Both add services to a project |
| 4d | Activity, Members, SSO, Account, sign-up and invitations | Activity needs the events that 4a to 4c start to record |
| 4e | Analytics, Uptime, Errors, Cron jobs | Analytics and Errors need Umami and GlitchTip running on the server |
| 4f | Usage, Storage, AI, Add-ons | Little used so far |
| 4g | Platform admin, with the public docs and status pages | Used by one person, and works in the classic dashboard |

Details for 4b to 4g are at the end. Each gets its own plan before it is built.

## What was found on 2026-12-16

In the code:

1. **The panel counts on the router and never checks it.** A new version joins the network of the router (`EDGE_NETWORK`). Without that network a deployment fails at its last step with Docker's own words, and with a stopped router the panel still says "Live".
2. **A verified address starts working only after the app's next deployment.** Template apps can't be deployed again, so they never get one.
3. If registering the certificate fails, verifying again doesn't retry it, although the code says so (`DomainsService.verify_for_tenant` returns early).
4. Only the first 100 records of a zone and the first 50 zones are read, without saying so.
5. Any member can change domains, DNS and mail, and none of it is recorded.
6. The domains of a removed app stay, and go to the next app with that name.

## Global Constraints

- Every new query is limited to the team; another team gets 404, with a test.
- Nothing invented: what can't be checked is `null` and the screen says so. Never "Live" for an address that wasn't seen to point here.
- New columns in an Alembic migration (`0011`), not in the startup ALTERs.
- Every new `/api/v1` route is sorted in `tests/test_plugin_guards.py`, and each new dashboard action has a `tetra` command. DNS writes stay out of MCP (ADR 0012).
- No file outside `apps/console/src/plugins/` imports a plugin, and no plugin imports another. Nothing is imported from `apps/web`.
- Interface text: plain words, sentence case, no em dashes.
- Secret values never reach a log or the audit log.
- No push, deploy or change on a server. Only one `pytest` at a time, because all runs share one database file.

## Review Focus

1. Two containers naming the same address: the router must never get a configuration it refuses, because that would cut off every app.
2. Docker, Cloudflare or DNS doesn't answer: the page still opens and only that part says so.
3. A domain without a zone here (DNS kept elsewhere), and a zone without any address: both pages make sense.
4. An address at the top of a domain (`example.com`), where many DNS providers refuse a CNAME.
5. A record changed elsewhere while its form is open: the person sees the refusal and the current records.

## Tasks

### 1. Record who changed what
Migration `0011_audit_team`: `audit_events.tenant_id` (`String(36)`, nullable, indexed). Older rows keep `NULL` and stay visible to platform admins only.
Create `app/services/audit.py`: `def record(session: AsyncSession, admin: AdminUser, action: str, target: str, details: str = "") -> None`. It adds the event with `tenant_id=admin.tenant_id` to the caller's transaction, so a change that fails leaves none.
Record `domain.add|verify|delete` (target: the hostname) and `dns.record_add|record_change|record_delete|import|setting|dnssec|purge` (target: the zone's name; details: type and name of the record, never its content, because TXT records can hold keys).
Tests `tests/test_audit_team.py`: `test_event_belongs_to_the_team`, `test_failed_change_leaves_no_event`, `test_txt_content_is_not_recorded`, `test_older_events_have_no_team`.

### 2. Owners and admins change domains, members look
Add `Depends(require_team_manager)` to every POST, PUT, PATCH and DELETE under `/domains` and `/dns`. Its refusal becomes "Only owners and admins can change this.", which plugins use too.
Tests `tests/test_domain_roles.py`: a member gets 403 on each of the ten routes and 200 on the reads; owner, admin and platform admin pass.

### 3. Read every zone and record
`CloudflareClient.list_zones` and `list_dns_records` go on until `result_info.total_pages`. Both keep their cache keys.
Tests in `tests/test_dns.py`: `test_reads_all_pages_of_records` (3 pages), `test_reads_all_pages_of_zones`, `test_answer_without_result_info_is_one_page`.

### 4. A route that doesn't touch the app
Create `app/modules/domains/routes_stack.py`:
- `def route_compose(hostnames: list[str], upstream: str) -> str`: one idle container (image from the new setting `EDGE_ROUTE_IMAGE`, default `lucaslorentz/caddy-docker-proxy:alpine`, which the router already uses; `entrypoint: ["sleep", "infinity"]`, `network_mode: none`, 16 MB, `restart: unless-stopped`) with the labels `tetra: "http://a.example, http://b.example"` (sorted) and `tetra.reverse_proxy: "<container>:<port>"`.
- `class DomainRoutes(engine: DockerEngine)`: `async def sync(session, tenant_id, project) -> None` writes stack `{project}_domains` for the verified addresses, or removes it when there are none; `async def remove(project) -> None`. A lock per app.

`DockerEngine.public_container(project) -> tuple[str, str] | None` finds the app's container with a `tetra` label and returns its name and the port from `tetra.reverse_proxy`. The name stays the same when an app is replaced, so deploying needs no change to the route.
`_stack` in `DeploysService` no longer passes `extra_hosts` to `apply_edge`, and that parameter goes, with its test in `tests/test_domains.py`: an address must be in one place only. The health check keeps using the first own address as its host.
`sync` runs after verify and delete, and after a deployment goes live. Names ending in `_domains` are refused for new apps in `app/services/stack_names.py`, and such stacks aren't listed as apps. Removing an app (all callers of `remove_app_data`) removes its route and its `Domain` rows, with their Cloudflare hostnames.
Imported apps have no `tetra` label: `POST /domains` answers 409 "This app was imported. Its addresses are still set up on the server." An app without the label for another reason keeps the domain at "connecting" with the reason "Deploy the app once more."
Tests `tests/test_domain_routes.py`: `test_route_names_the_container_and_port`, `test_app_is_not_restarted` (the engine gets no call for the app's own stack), `test_no_address_is_in_two_places`, `test_last_address_removes_the_route`, `test_template_app_gets_a_route`, `test_imported_app_is_refused`, `test_removed_app_takes_its_domains_along`, `test_first_deployment_after_verifying_adds_the_route`.
In `tests/test_real_docker.py`, with the real router image: an address opens the app, a second one works without a new container for the app, a new version keeps both, and a deleted address stops working while the other goes on.

### 5. Say when visitors can't get in
Settings gain `EDGE_CONTAINER` (default `tetra-caddy`). Create `app/services/edge_status.py`: `async def edge_status(engine) -> EdgeStatus` with `works: bool | None` and `reason: str`. `None` when Docker can't be asked or no router is configured.
Before a deployment goes live the panel creates the network if it is missing (`DockerEngine.ensure_network`). When the router doesn't run, the deployment goes on and its log says "! visitors can't reach apps: the router isn't running on this server".
`GET /domains/routing` returns the status. `scripts/check-production.sh` prints it as a warning and never blocks a start.
Create `scripts/install-edge.sh`, like `install-registry.sh`: creates the network and the router with label prefix `tetra`, listening on `127.0.0.1:8090`, and can be run again safely. After Docker lost the network, a router that is still there has to be disconnected from the old one and connected to the new one of the same name before it starts (tried on 2026-12-16). `docs/OPERATIONS.md` gets a section for it. It is not run on the live server as part of this plan.
Tests `tests/test_edge_status.py`: running, stopped, missing network, Docker silent, no router configured; `test_deployment_creates_the_missing_network`, `test_deployment_log_says_the_router_is_stopped`.

### 6. The true state of an address
`DomainsService.verify_for_tenant` on a verified address tries the certificate and the route again.
Create `app/modules/domains/state.py`: `async def state_of(domain, *, resolver, cf, edge) -> AddressState` with
- `state`: `waiting` (ownership not proven), `connecting`, `live`
- `points_here: bool | None`: the CNAME is the target, or the address shares an IP with the target. Looked up with `dig`, 3 seconds at most. The panel never opens the address itself, so a hostname can't be used to reach into the server's network.
- `certificate`: `active`, `waiting`, `none` (not handled here) or `unknown`, from `get_custom_hostname`
- `reason`: one sentence saying what is missing, empty when live

`live` needs all of: verified, points here, certificate `active` or `none`, router running. `DomainSummary` gains these four fields.
Create `app/modules/domains/api.py` with `GET /console/projects/{slug}/domains?env=` and `POST` to the same address with `{app, hostname}`, finding the project through `ConsoleService`. Answer: `{addresses: DomainSummary[], automatic: string | null, canAdd: boolean}`. Verify and delete keep their addresses.
CLI: `tetra domains list` shows state and reason; new `tetra domains check <hostname>`. MCP `list_domains` returns the new fields.
Tests `tests/test_domain_state.py`: one for each state, `test_lookup_that_hangs_gives_none`, `test_top_level_domain_matches_by_ip`, `test_verify_again_retries_the_certificate`; `tests/test_console_domains.py`: shapes, another team gets 404, a preview environment can't add.

### 7. A place for tabs on a domain's page
`Contributes.domain_tabs` in `app/plugins.py` and `"domain_tabs"` in `PLACES` of `src/contract/plugins.ts`. Domains adds `domains.dns` ("DNS", 10) and `domains.web` ("Web", 20).
Registry: `DomainScreenProps = { domain: DomainEntry; role: Role; searchParams }`, and `openScreen` takes the new place.
Create `src/contract/domains.ts` (`DomainsOverview`, `DomainEntry`, `DnsRecord`, `ZoneSettings`, `Address`, `ProjectAddresses`), field names as the backend sends them.
Create `src/app/(console)/domains/[name]/page.tsx` (redirects to the first tab) and `[name]/[tab]/page.tsx`: name, tabs as in a project, "Domain not found." with a link back.
Regenerate the manifest and OpenAPI snapshots.
Tests: `tests/test_plugin_manifests.py`, `registry.test.ts` (covers the new place by itself), `domain-page.test.tsx`: tabs of plugins that are off are gone, unknown domain, unknown tab.

### 8. Sample data
`src/sample/domains.ts`, kept in the store and answered by `src/sample/backend.ts` at the same addresses: `harborcafe.example` (zone with 8 records, one live address), `northlight.example` (zone, no address, one mail domain), `oldshop.example` (no zone here, one waiting address). Adding, proving (the second try succeeds) and deleting work. `hard-case.ts` gains a zone with 250 records and one that can't be read.
Tests in `backend.test.ts`: the answers have the contract's shape; roles; switching Domains off answers `plugin_disabled`.

### 9. Domains and the DNS tab
In `src/plugins/domains/`:
- `domains-page.tsx`: each domain with where its DNS is kept, the projects it opens and its number of mailboxes. Search from 10 domains on. A provider that fails says so above the list. Empty: "No domains yet." and how to add one.
- `dns-tab.tsx`, `records.tsx`, `record-form.tsx`: list with search and type filter, add, edit, delete after asking. Types A, AAAA, CNAME, MX, TXT, NS, SRV, CAA; priority only for MX and SRV; "Send traffic through Cloudflare" only for A, AAAA and CNAME. After a refusal the form stays open, filled in, and the list is read again.
- `zone-file.tsx`: download, and import from a file or pasted text, showing the number of records before it starts.
- No zone here: "The DNS of this domain is kept elsewhere." and the records its addresses need.

Members see all of it without the buttons.
Tests beside each file: the cases above, keyboard use of the form, 250 records, the failed provider.

### 10. The Web tab and a project's Domains tab
- `address-list.tsx`, used by both: address, app, state in words, the reason, and for `waiting` the TXT and CNAME with a copy button each. For the top of a domain it adds: "If your DNS provider refuses a CNAME here, use its ALIAS or ANAME record." Buttons: Check again, Delete (type the address).
- `web-tab.tsx`: the addresses under this domain with their project; below, when the zone is here, `zone-settings.tsx`: encryption mode, always HTTPS, security level, development mode, DNSSEC, empty the cache, and visits in the last 7 days. A setting that can't be read shows "Not known" instead of a value.
- `project-domains.tsx`: the automatic address, the own ones and "Add a domain" for the chosen app. An imported app gets the sentence from task 4.
- `new-domain.tsx` for "+ New": choose project and app, then the address, then the records to add.
- When `/domains/routing` says it doesn't work, one notice on top: "Visitors can't reach apps on this server right now." Platform admins also see the reason.

Tests beside each file: every state, a check that changes the state, deleting with the wrong name, an app without an address, notice on and off.

### 11. Old links and the whole way through
`src/lib/classic.ts`: `dns` leaves `SCREENS`, and `/domains/:name/:path*` shrinks to `/domains/:name/mail`, which stays until 4b. New list `MOVED`, with `/dns/:path*` to `/domains`. The three `later(...)` screens of the plugin go.
Playwright with sample data: connect a domain to a project, prove it, see it live, delete it; add and delete a record; both at 375 px and in dark mode, with the accessibility check. With real builds (`test:real`): both pages open, and a claim shows its records.
Then everything: `pytest`, `ruff check .`, `pnpm console:check`, `pnpm web:check`, the real Docker job. Update `CLAUDE.md`, `.torsor/`, `apps/console/README.md`, and the spec ("Fixed places" gains `domain_tabs`).

## Before it goes live

Not part of building it. Each needs the owner's go-ahead:
1. The router, its network and the image registry must run on the server.
2. Check that the Cloudflare token may manage certificates (ADR 0009), and prove once with a real domain that Cloudflare reaches the router on its public port, which only lets Cloudflare in. Until this works, own addresses stay at "connecting" and the screen says why.

## Not in this part

- Stopping another team from holding a hostname it can't prove. A pending claim blocks everyone else today. Only matters once strangers have accounts.
- Buying or moving domains, DNS kept outside Cloudflare, adding the proof records by itself.
- Own addresses for imported apps.

## The later parts

Endpoints are under `/api/v1`. "Gone" lists what leaves `src/lib/classic.ts`. Every part adds its events through `app/services/audit.py`, answers the same endpoints in `src/sample/backend.ts`, and has backend, component and Playwright tests like 4a.

### 4b. Mail
- **Plugin:** `mail`, with `domain_tabs` `mail.mail` and the "+ New" item `mail.mailbox`.
- **There:** `/mail`, `/mail/domains`, `/mail/mailboxes`, app passwords, aliases, quarantine, DKIM, relay hosts.
- **Missing:** owner and admin check on writes, events, the answer for one domain only, the DNS records mail needs compared with those that exist.
- **Sample:** two domains, mailboxes near their limit, an alias, held messages.
- **Tests:** a password is shown once and never recorded, deleting a mailbox asks for its name, Mailcow silent, Domains switched off takes Mail along.
- **Gone:** `mail`, `/domains/:name/mail`.

### 4c. Databases and Templates
- **Plugins:** `databases` (page `/projects/{project}/databases/{id}`, "+ New", settings "Backups") and `templates` ("+ New").
- **There:** all of `/databases`, `/apps/catalog`, `/apps/install`, start, stop, restart and volumes of an app.
- **Missing:** a project's backups in one answer, the owner and admin check, events, Move a service and removing one service (open since stage 3; `/teams/{team}/apps/{app_id}/move` exists).
- **Sample:** the four engines, one failed backup, 12 templates.
- **Tests:** connection details only on request, restoring asks for the name, a template with a volume survives a restart.
- **Gone:** `databases`, `apps`, and `dashboard`, `deploys`, `logs`, which stage 3 already replaced.

### 4d. Activity, Members, Account
- **Plugin:** `core` (`core.activity`, `core.members`, `core.general`), with the SSO settings.
- **There:** `/team`, invitations, member roles, `/sso`, `/account` with `/2fa`, `/tokens` and `/password` under it, `/audit` for platform admins.
- **Missing:** `GET /activity` for the team, with pages and a filter; events for sign-ins, deployments, variables and member changes.
- **Sample:** 60 events, four members, one open invitation, one token.
- **Tests:** a team never sees another team's events or the older ones without a team, the last owner can't leave, invitation and SSO links keep working from today's addresses.
- **Gone:** `account`, `team`, `/auth/register`, `/auth/accept-invite`, `/auth/sso/:path*`.

### 4e. Analytics, Uptime, Errors, Cron jobs
- **Plugins:** `analytics` (tab and card), `uptime` (card, settings "Alerts"), `errors` (card), `cron` (settings).
- **There:** `/apps/{project}/analytics`, `errors`, `compute`; `/account/monitors`, `/account/notifications`; `/jobs` with its runs.
- **Missing:** an optional project on cron jobs and monitors, changes between up and down kept for 90 days, the cards' answers under `/console/projects/{slug}/cards/*`. Afterwards `NotBuiltError` goes.
- **Sample:** a month of visits, one outage, two errors, a failed job.
- **Tests:** each part is gone when its plugin is off and says so when its source fails, history starts at the first check, unlinked jobs are listed in team Settings.
- **Gone:** `jobs`, `monitors`.
- **On the server first:** Umami and GlitchTip must run, or Analytics and Errors stay empty.

### 4f. Usage, Storage, AI, Add-ons
- **Plugins:** `usage` (menu), `storage`, `ai`, `addons`.
- **There:** `/usage`, `/billing/*`, `/storage/*`, `/ai/*`, `/cloudflare/*`.
- **Missing:** events, and a clear answer for what isn't set up on the server. Only today's AI screens move; new AI features wait for Janus.
- **Sample:** a plan near its limit, charges, one bucket, one key.
- **Tests:** a key is shown once, anything that costs money asks first with the price, nothing set up.
- **Gone:** `ai`, `storage`, `marketplace`.

### 4g. Platform admin
- **Plugin:** `core` and `importers`, in `admin_sections`.
- **There:** `/admin/overview`, `/tenants`, `/plans`, `/billing/pricing`, `/billing/credits/overview`, `/audit` with its download, `/infra/servers`, `/importers/runs`.
- **Missing:** whether the router and the other services run (from task 5), shown on the first page.
- **Sample:** three teams, two plans, 200 events.
- **Tests:** nobody but platform admins gets in, by screen and by endpoint.
- **Gone:** `super-admin`, `tenants`, `plans`, `credits`, `audit`, `docs`, `status`. After this the classic dashboard isn't needed, and stage 5 can delete it.
