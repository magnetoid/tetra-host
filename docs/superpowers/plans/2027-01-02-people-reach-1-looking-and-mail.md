# What people can reach, part 1: looking and mail

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An owner gives a member some projects to look at, or only their mail, and nothing else can be reached by any way in.

**Architecture:** One table of rules (`app/services/reach.py`) is asked by `get_current_api_admin` for every request of a limited person. An endpoint without a rule is closed. The rule finds the project and says what is needed; the services then answer only what the person may see.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, Alembic, Next.js 16 console, argparse CLI.

**Spec:** `docs/superpowers/specs/2026-12-25-accounts-design.md` (approved), step 2.

**What is different from the spec's order, and why:** the spec puts a network for each project first, because code that somebody deploys can reach the other projects' databases on the shared network. Nobody deploys anything in this part, so it doesn't need that. "Works on it" comes in part 2, with the networks. Until then it isn't offered anywhere, so nobody believes they gave it.

## Global Constraints

- Everybody who is in an account today keeps everything they can do. `reach` starts as `all`.
- Only members can be limited. Made an admin or owner: `reach` becomes `all` and their rows go.
- A project that the person doesn't have answers 404 "Project not found.", exactly as one that doesn't exist.
- No rule: 403 "You can use only the projects you were given."
- What they were given is read on every request, also for API keys and AI apps.
- "Only looks" shows no value of any variable, no connection data, no backups and allows no change.
- Mail counts for a project only when that is written down (`TenantResource.project_id`), never by guess.
- Words: account, team, project. Never "tenant" in what people read. No em dashes.
- Migration `0040_people_reach`, after `0035_popular_repos` (re-parented by whichever merges later).
- SQLite 3.26 and PostgreSQL. Every change leaves an audit event in the same transaction.

## Review Focus

- A limited member uses an API key, an AI app or an open log that is older than the limit: it holds for those at once, and the open log ends within a minute.
- A mail domain that no project has written down, though an app of the project is on it: the person doesn't see it, and the owner is asked to say where it belongs before giving its mail.
- A mailbox address with capitals, or an alias known only by its number, of another project's domain: 404.
- The last project of a limited person is deleted: an empty page that says whom to ask, not an error.
- Somebody is invited with a project that is deleted before they accept: they join without it.

---

### Task 1: What is kept

**Files:**
- Create: `app/models/reach.py`, `alembic/versions/0040_people_reach.py`
- Modify: `app/models/admin.py`, `app/models/team.py` (`TenantInvite.reach`), `app/models/deploy_hook.py` (`created_by`), `app/models/sso.py` (`new_people_reach`), `app/models/__init__.py`, `app/modules/deploys/hooks.py`
- Test: `tests/test_reach_kept.py`

**Interfaces:**
- Produces: `AdminUser.reach: str` (`REACH_ALL = "all"`, `REACH_CHOSEN = "chosen"`), `AdminUser.looks_after_mail: bool`; `ProjectAccess(person_id, project_id, tenant_id, project: "none"|"look", mail: bool)`, unique on person and project, deleted with either; `TenantInvite.reach: str` (JSON, `""` for everything); `DeployHook.created_by: str | None`; `TenantSSO.new_people_reach` (`all` for rows that exist, `chosen` for new ones).

- [ ] **Step 1:** Failing tests: `test_everybody_keeps_everything_after_the_update` (upgrade a database of 0035 with a member; `reach == "all"`), `test_access_goes_with_the_project_and_with_the_person`, `test_a_hook_remembers_who_made_it`.
- [ ] **Step 2:** Run, expect failures about missing columns.
- [ ] **Step 3:** Models and migration, with `server_default`s.
- [ ] **Step 4:** Run with `tests/test_alembic*.py` on SQLite and PostgreSQL, expect pass.
- [ ] **Step 5:** Commit `feat(team): what a person can reach is kept`.

### Task 2: The gate

**Files:**
- Create: `app/services/reach.py`
- Modify: `app/api/deps.py`, `app/routes/deps.py`, `app/modules/oidc/routes.py`, `/graphql`
- Test: `tests/test_reach_rules.py`

**Interfaces:**
- Produces:
  - `RULES: dict[str, Rule]`, key `"GET /console/projects/{slug}"`; `Rule(need: "own"|"filtered"|"look"|"mail", project: "slug"|"deployment"|"mail_domain"|"mailbox"|"alias"|"body_domain"|"query_domain"|None)`; `CLOSED: frozenset[str]` of those closed on purpose
  - `class Reach: everything: bool; projects: dict[str, Access]` (project id → `look: bool, mail: bool`), on `request.state.reach`
  - `async def ensure_may(request, session, admin) -> None`, called by `get_current_api_admin` after the person is known, for people and AI apps alike

What is open to a limited person in this part:

| Need | Endpoints |
|---|---|
| own | `/auth/me`, `/auth/logout`, `/account` with photo, password, 2FA and tokens, `/meta/capabilities`, `/status` |
| filtered | `GET /console/projects` |
| look | `GET /console/projects/{slug}` and below it `map`, `apps/{app}`, `deployments`, `deployments/{id}`, `logs`, `volumes`, `variables`, `domains`, `analytics` (with `report` and `cloudflare`), `cards/logs`, `cards/visitors`, `cards/uptime`, `cards/usage`, `cards/errors`; `GET /deploys/{deployment_id}/logs/stream` |
| look or mail | `GET /console/projects/{slug}` (only its name for mail) |
| mail | `GET /console/projects/{slug}/mail`, `GET /mail/domains/{domain}`, mailboxes and their app passwords, aliases, quarantine of one domain, a mailbox's backups and restoring it |

Everything else is in `CLOSED`, among it connection data, settings, backups, checks, jobs, buckets, AI keys, DNS, adding or removing a mail domain, the lists of the whole account, the team, `/console/activity`, hooks and everything of platform admins.

- [ ] **Step 1:** Failing tests: `test_every_endpoint_is_sorted` (reads the OpenAPI document; each operation is in `RULES`, `CLOSED` or needs no sign-in), `test_nothing_of_another_project_opens` (goes through every rule as a limited person with another project's ids: 403 or 404, same text as for one that doesn't exist), `test_the_old_pages_graphql_and_signing_in_elsewhere_are_closed`, `test_a_key_and_an_ai_app_have_the_reach_of_their_person`, `test_taking_a_project_away_works_at_once`, `test_people_with_everything_can_do_what_they_could` (owner, admin, member: every endpoint answers the same status with and without the gate).
- [ ] **Step 2:** Run, expect failures.
- [ ] **Step 3:** Implement. A mailbox and a domain are compared in lower case. An alias is looked up at the mail server by its number, and one that isn't found answers 404.
- [ ] **Step 4:** Run, expect pass. Take one rule out by hand and see a test fail.
- [ ] **Step 5:** Commit `feat(team): a limited person reaches only what they were given`.

### Task 3: Answers say nothing about the rest

**Files:**
- Modify: `app/modules/console/service.py`, `app/modules/console/map.py`, `app/modules/mail/project_api.py`, `app/modules/mail/api.py`, `app/api/deps.py` (`require_mail_keeper`), `app/modules/deploys/` (the open log), `app/modules/core/api.py`, `app/plugins.py` (`Item.for_limited: bool = False`) and the manifests of what is open
- Test: `tests/test_reach_answers.py`

**Interfaces:**
- Consumes: `request.state.reach`
- Produces: `CapabilitiesPerson.reach: "all"|"chosen"`, `ProjectSummaryOut.access: "all"|"look"|"mail"`; `require_mail_keeper` lets owners and admins, members with `looks_after_mail`, and those with mail of that project change mail.

- [ ] **Step 1:** Failing tests: `test_no_answer_names_what_they_dont_have` (a mark in the name of every project, app, database, domain, mailbox, check, job and person outside; every open endpoint is asked and searched for it), `test_looking_shows_no_secret` (known values in variables, secret or not, and in connections; searched for in every answer), `test_only_mail_shows_the_name_and_the_mail_tab`, `test_mail_without_a_project_is_left_out`, `test_who_looks_after_mail_changes_only_that_mail`, `test_a_member_without_the_tick_still_cant_change_mail`, `test_an_open_log_ends_when_the_project_is_taken_away`, `test_the_menu_has_only_what_works`.
- [ ] **Step 2:** Run, expect failures.
- [ ] **Step 3:** Implement. For them `variables` answers `value: null, secret: true` for each key, and no reference to a service outside the project.
- [ ] **Step 4:** Run with the whole mail and console tests, expect pass. Update the snapshots.
- [ ] **Step 5:** Commit `feat(team): answers leave out what a person can't reach`.

### Task 4: Giving it

**Files:**
- Modify: `app/modules/team/{api,schemas,service}.py`, `app/modules/sso/`, `tetra_cli/commands/team.py`, `tetra_cli/client.py`, `tests/test_plugin_guards.py`, `tests/test_audit_complete.py`, `apps/console/src/plugins/core/activity-words.ts`
- Test: `tests/test_reach_giving.py`, `tests/test_cli_reach.py`

**Interfaces:**
- Produces: `PUT /api/v1/team/members/{id}/reach` and `reach` in `POST /team/invites`, both taking `ReachIn(everything: bool, looks_after_mail: bool = False, projects: list[ProjectReachIn(project: slug, look: bool, mail: bool)] = [])`; `TeamMemberSummary.reach: ReachOut`; audit action `team.reach`; `tetra team reach EMAIL [--everything] [--look SLUG] [--mail SLUG]`, `tetra team invite … [--look SLUG] [--mail SLUG]`. Not in MCP.

- [ ] **Step 1:** Failing tests: `test_only_an_owner_gives_it`, `test_only_members_are_limited` (409 "Admins and owners reach everything."), `test_made_an_admin_they_reach_everything_again`, `test_mail_needs_a_domain_that_is_in_the_project` (409 "Put the mail domain into the project first."), `test_an_invitation_carries_it_and_leaves_out_deleted_projects`, `test_single_sign_on_gives_nothing_to_new_people_unless_told`, `test_an_invitation_counts_also_through_single_sign_on`, `test_limiting_somebody_switches_off_their_hooks` (answer names the apps; hooks without a name are listed), `test_two_owners_change_it_at_once` (with `tests/two.py`).
- [ ] **Step 2:** Run, expect failures. **Step 3:** Implement. **Step 4:** Run, expect pass.
- [ ] **Step 5:** Commit `feat(team): an owner chooses what a member can reach`.

### Task 5: In the console

**Files:**
- Create: `apps/console/src/plugins/core/reach-form.tsx`, `reach-form.test.tsx`, `apps/console/e2e/reach.spec.ts`, `apps/console/e2e-real/reach.spec.ts`
- Modify: `members-manager.tsx`, the project's layout and tabs, Projects when empty, `src/contract/team.ts`, `src/contract/plugins.ts`, `src/sample/backend.ts` with a limited person to sign in as

What the owner sees beside each member, and in the invitation:

```
Iva Example     Member     Website, mail of Blog        Change

What Iva can reach
( ) Everything in this account
      [ ] Looks after mail
(•) Only what I choose
      Project      Looks       Looks after its mail
      Website      [x]         [ ]
      Blog         [ ]         [x]
      Shop         [ ]         No mail in this project
```

- [ ] **Step 1:** Failing tests: the form sends what was chosen; a project without mail says so; admins and owners have no such choice; a limited person sees only their projects, no "+ New", Team, Usage or Analytics in the menu, and no button that would answer 403; with no project: "You don't have any projects here yet. Ask an owner of Harbor Cafe."
- [ ] **Step 2:** Run, expect failures. **Step 3:** Implement. **Step 4:** vitest, tsc, eslint, Playwright (phone, dark, keyboard), expect pass.
- [ ] **Step 5:** Real backend: an account is made, its owner invites a member with one project, and that member sees one project.
- [ ] **Step 6:** Commit `feat(console): an owner chooses what each member can reach`.

### Task 6: Documents and review

- [ ] `docs/OPERATIONS.md`, `CLAUDE.md` ("Sort every new route also in `app/services/reach.py`"), ADR `0038-people-reach-only-what-they-were-given.md`, roadmap.
- [ ] The whole backend on SQLite, the new tests on PostgreSQL, the whole console.
- [ ] An independent reviewer who tries to get past the gate. Fix what they find, tests first.

## Part 2, a plan of its own

A network for each project, "Works on it", and pushes from Git by limited people. After that step 3 of the spec: a platform admin opens an account for an hour.
