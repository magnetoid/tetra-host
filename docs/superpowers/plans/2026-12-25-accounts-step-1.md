# Accounts: implementation plan, step 1

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Platform admins see every account with its owner, people, projects and use of its plan, make a new one with a link for its owner, and can give a customer an owner back; owners can make other owners.

**Architecture:** A new core module `platform_accounts` answers `/api/v1/admin/accounts…` from what is in the database, and reuses `TeamService` for people and `ConsoleService` for projects. The console's section "Teams" in Platform admin becomes "Accounts", with a page for each. No table and no column is added.

**Tech stack:** FastAPI, async SQLAlchemy; Next.js 16, React 19, Vitest, Playwright; argparse. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-25-accounts-design.md`, step 1 of its Order only. What people can reach (2) and opening an account (3) get their own plans.

**Starts from** branch `accounts`, which stands on `project-map`. It is merged after pull request 75 and the map.

## Global constraints

- Only platform admins reach `/admin/accounts…`. Everybody else gets 403, without learning whether an account exists.
- A platform admin never sees or sets a customer's password. The link is answered once and never logged; only its hash is kept. It works for 14 days, once.
- An account always keeps at least one active owner, once it has one.
- What a platform admin changes in an account is recorded in that account, under the admin's own email.
- An email belongs to one account.
- The page works when Docker, the mail server or the plugin Usage is off. What can't be known is `null` in the answer and "Unknown" on the page, never 0.
- Present endpoints (`/tenants…`, `/team…`, `/tenant-admins`) keep their answers. `POST /team/invites` still refuses the role `owner`.
- Interface text: plain words, sentence case, no em dashes, "account" and "team", never "tenant". Client components import no server ones. No file outside `apps/console/src/plugins` imports a plugin.
- The sample backend answers what the real one does. New routes are sorted in `tests/test_plugin_guards.py`; snapshots with `UPDATE_SNAPSHOTS=1`.
- Tests call no provider and don't import `tests.conftest`.

## Review focus

1. The new account's owner email already belongs to somebody else: nothing is left behind, no account without an owner. (Task 2)
2. Two accounts with the same name, or a name without a single Latin letter: both get an address of their own. (Task 2)
3. The owner lost the link before using it: a new one can be made and the old one stops working. (Tasks 2, 5)
4. Two owners make each other an admin at the same moment: one of them stays an owner. (Task 1)
5. The mail server or Docker doesn't answer: the page still opens within its usual time, and says "Unknown". (Tasks 2, 5)

## Files

| File | For |
|---|---|
| `app/modules/team/service.py`, `app/models/team.py` | Making owners, inviting an owner |
| `app/services/audit.py` | A record filed under another account |
| `app/modules/platform_accounts/{__init__,plugin,schemas,service,routes}.py` | Everything of `/admin/accounts` |
| `app/modules/console/service.py` | Projects of an account other than one's own |
| `tetra_cli/{client,cli}.py` | `tetra accounts`, `tetra team role … owner` |
| `apps/console/src/contract/accounts.ts`, `src/sample/accounts.ts` | Types, sample |
| `apps/console/src/plugins/core/platform/accounts-screen.tsx`, `account-list.tsx`, `new-account.tsx`, `account-page.tsx`, `account-people.tsx` | The two pages |
| `apps/console/src/app/(console)/admin/accounts/[slug]/page.tsx` | The address of one account |

---

### Task 1: Owners can be made and unmade

**Files:** Modify `app/models/team.py`, `app/modules/team/service.py`, `app/services/audit.py`, `tetra_cli/cli.py`. Test `tests/test_team_owners.py`, `tests/test_cli.py`.

**Interfaces, produced:**
- `GIVABLE_ROLES = INVITABLE_ROLES | {ROLE_OWNER}` in `app/models/team.py`
- `TeamService.change_role(tenant_id: str, member_id: str, role: str) -> AdminUser` accepts `owner`
- `TeamService.create_invite(tenant_id, inviter, email, role, *, as_owner: bool = False)`; with `as_owner` the role is `owner`, whatever `role` says
- `record(session, admin, action, target, details="", *, account: str | None = None)`; `account` is the id of the account it is filed under, else the admin's own

- [ ] **Step 1: Write the failing tests** in `tests/test_team_owners.py`, with a team of an owner, an admin and a member made as in `tests/test_team_api.py`:
  - `test_an_owner_makes_another_owner`: `POST /team/members/{id}/role` with `owner` answers 200 and role `owner`; that person can now invite.
  - `test_an_owner_becomes_an_admin_while_one_stays`: 200 with two owners; for the last one 400, `"An account must keep at least one owner."`
  - `test_admins_and_members_make_nobody_an_owner`: 403 for both.
  - `test_nobody_of_another_account_is_changed`: 404.
  - `test_an_invitation_from_a_team_cannot_be_for_an_owner`: `POST /team/invites` with `owner` is still 400.
  - `test_somebody_removed_is_not_made_an_owner`: for an inactive member 404. Otherwise an account could keep only an owner who can't sign in.
  - `test_the_owners_are_read_under_a_lock`: compile the query of `_active_owner_count` for PostgreSQL and find `FOR UPDATE` in it. SQLite has one writer at a time.
  - `test_a_record_can_be_filed_under_another_account`: `record(..., account=other)` gives the event `tenant_id == other` and the admin's email.
- [ ] **Step 2:** `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_team_owners.py`. Expected: these fail, except the 403, 404 of another account and invitation ones, which hold today.
- [ ] **Step 3:** Implement. `_active_owner_count` selects with `.with_for_update()`. Both "A tenant must keep at least one owner." become "An account must keep at least one owner."; change the sample's text (`src/sample/team.ts`) too.
- [ ] **Step 4:** `tetra team role MEMBER_ID owner`: add `owner` to the choices, with a test in `tests/test_cli.py` that it is sent.
- [ ] **Step 5:** Run `tests/test_team_owners.py tests/test_team_api.py tests/test_privilege_escalation.py tests/test_audit_team.py tests/test_cli.py`. Expected: all pass.
- [ ] **Step 6:** Commit `feat(team): an owner can make another owner`.

### Task 2: `/admin/accounts`

**Files:** Create `app/modules/platform_accounts/`, `tests/test_platform_accounts.py`. Modify `app/modules/__init__.py`, `app/modules/console/service.py`, `tests/test_plugin_guards.py`, both snapshots.

**Interfaces, consumed:** Task 1's `create_invite(as_owner=True)`, `change_role`, `record(account=)`; `QuotaService(session, id).usage()`; `MailService(request).usage_for_tenant(session, id)`.

**Interfaces, produced:**
- `ConsoleService(session, admin, request, *, team: str | None = None)`: the team whose projects are read, else the admin's own. Only `projects()` is called with it.
- `AccountsService(session, request)` with `list(limit, offset)`, `one(slug)`, `create(admin, name, owner_email, plan_key)`, `invite_owner(admin, slug, email)`, `change_role(admin, slug, person_id, role)`; raises `AccountError(message, status_code)`.

| Endpoint | Body | Answer |
|---|---|---|
| `GET /admin/accounts?limit=&offset=` | | `AccountRow[]` |
| `POST /admin/accounts` | `name`, `owner_email`, `plan_key=""` | 201 `{account: AccountRow, link: OwnerLink}` |
| `GET /admin/accounts/{slug}` | | `AccountDetail` |
| `POST /admin/accounts/{slug}/owner-link` | `email` | 201 `OwnerLink` |
| `POST /admin/accounts/{slug}/people/{person_id}/role` | `role` | `AccountPerson` |

```python
class AccountRow(BaseModel):
    slug: str; name: str; status: str; plan_key: str   # "" without a plan
    is_platform: bool                                  # the panel's own account
    owners: list[OwnerName]                            # {name, email}, active ones, the oldest first
    people: int                                        # active
    projects: int
    last_sign_in: datetime | None                      # the latest of its people

class AccountPerson(BaseModel):
    id: str; name: str; email: str; role: str; second_step: bool; last_sign_in: datetime | None

class AccountUse(BaseModel):
    apps: int; domains: int; mailboxes: int | None                          # None: the mail server didn't answer
    apps_limit: int | None; domains_limit: int | None; mailboxes_limit: int | None  # None: no limit (the panel's own)

class AccountDetail(AccountRow):
    plan_name: str; team: list[AccountPerson]; invites: list[AccountInvite]  # {id, email, role, expires_at}
    use: AccountUse; project_list: list[view.ProjectSummaryOut]

class OwnerLink(BaseModel):
    email: str; accept_url: str; expires_at: datetime
```

- [ ] **Step 1: Write the failing tests** in `tests/test_platform_accounts.py`, with two accounts, `harbor` (owner, member, two projects, plan with 5 apps, an app) and `studio` (waiting for approval, no owner):
  - `test_only_platform_admins`: each of the five answers 403 to an owner and a member, for a slug that exists and one that doesn't.
  - `test_the_list`: waiting ones first, then by name; `harbor` has its owner's name and email, `people == 2`, `projects == 2`; removed people count nowhere. `limit=1&offset=1` gives the second.
  - `test_the_list_asks_the_same_number_of_questions_for_any_number_of_accounts`: count SQL statements with 2 and with 12 accounts; equal.
  - `test_one_account`: people with `second_step`, invitations that wait, `use.apps == 1`, `use.apps_limit == 5`, both projects.
  - `test_the_page_opens_without_docker_and_mail`: both fakes refuse; 200, `use.mailboxes is None`, project state `unknown`.
  - `test_a_new_account`: 201; status `active`, plan as asked; the link's page (`GET /auth/invite?token=`) says role `owner`; accepting it signs in, and that person's `GET /team` has one owner. The link is in no other answer and not in the log (`caplog`).
  - `test_an_email_that_is_taken_leaves_no_account`: 409 `"That email already belongs to somebody in another account."`; the list is as before. The same for the panel's reserved address.
  - `test_names_that_are_alike`: "Harbor Café" twice gives `harbor-cafe` and `harbor-cafe-2`; "Đorđe i Žika" gives `djordje-i-zika`; "Море" gives `account`, then `account-2`; an empty name or one over 120 characters is 422.
  - `test_an_unknown_or_archived_plan_is_refused`: 422 and no account. Without `plan_key` it gets the plan that new teams start on.
  - `test_a_new_owner_link_ends_the_old_one`: the first token is 404 afterwards. For somebody already in the account 409 `"They are in this account already. Make them an owner in the list of people."` For a rejected account 422.
  - `test_an_owner_is_made_for_a_customer`: the member becomes an owner; the last owner can't be made a member, 400; a person of another account is 404.
  - `test_the_account_sees_what_was_done`: after a role change by a platform admin, `GET /console/activity` of `harbor`'s owner has `team.role` with the admin's email.
- [ ] **Step 2:** Run them. Expected: all fail with 404.
- [ ] **Step 3:** Implement. The list makes four queries: accounts, active people, projects by account, plans. `create` works in the request's one transaction and only flushes, so a refusal leaves nothing. The short name: accents are taken off first (`unicodedata` NFKD, and đ as dj), because `slugify` alone makes `harbor-caf` of Café; then `slugify(…, fallback="account")`; with `-2`, `-3` and so on when taken, and one more try when the database says it was taken meanwhile. Records: `account.create` (target: slug), `team.invite`, `team.role`, all with `account=`. Domains are counted as `GET /usage` does.
- [ ] **Step 4:** Sort the routes in `tests/test_plugin_guards.py` beside `GET /(admin|admin/overview)$`, as `r"\w+ /admin/accounts(/|$)"`, core. Regenerate both snapshots; look at the difference: five routes and one core plugin, nothing else.
- [ ] **Step 5:** Run `tests/test_platform_accounts.py tests/test_plugin_guards.py tests/test_openapi_snapshot.py tests/test_plugin_manifests.py tests/test_platform_admin_gates.py tests/test_cross_tenant_isolation.py` and those whose name has `console`. Expected: all pass.
- [ ] **Step 6:** Commit `feat(accounts): platform admins see and make accounts`.

### Task 3: `tetra accounts`

**Files:** Modify `tetra_cli/client.py`, `tetra_cli/cli.py`, `tests/test_cli.py`, `CLAUDE.md` (the list of commands).

**Interfaces, produced:** `accounts()`, `account(slug)`, `create_account(name, owner_email, plan_key="")`, `account_owner_link(slug, email)` in the client.

- [ ] **Step 1: Write the failing tests** with `httpx.MockTransport`: `accounts list` prints name, owner, plan, state, people, projects; `accounts show harbor` prints people with "second step on" or "off", and "unknown" for mailboxes that are `null`; `accounts new "Harbor Cafe" --owner ana@harbor.example --plan small` prints the link and "It works once, for 14 days, and isn't shown again. Put your console's address in front of it."; `accounts owner-link harbor ana@harbor.example` the same.
- [ ] **Step 2:** Run. Expected: argparse refuses `accounts`.
- [ ] **Step 3:** Implement. The backend doesn't know the console's address, so the link has none, as in `tetra team invite`. The MCP server gets nothing: `tests/test_mcp*` must still pass unchanged.
- [ ] **Step 4:** Run `tests/test_cli.py` and the MCP tests. Expected: pass.
- [ ] **Step 5:** Commit `feat(cli): tetra accounts`.

### Task 4: The list of accounts, and a new one

**Files:** Create `contract/accounts.ts`, `sample/accounts.ts`, `accounts-screen.tsx`, `account-list.tsx`, `new-account.tsx`, `accounts.test.tsx`. Modify `app/modules/core/plugin.py`, `plugins/core/index.ts`, `sample/platform.ts`, `lib/moved.ts`, `lib/classic.ts`, `overview-screen.tsx`, `team-actions.tsx`, `change-plan.tsx`, and the tests that name `/admin/teams`. Delete `teams-screen.tsx`; its tests move to `accounts.test.tsx`.

**Interfaces, consumed:** Task 2's answers, as `AccountRow`, `AccountDetail`, `OwnerLink`, `NewAccountInput` in `contract/accounts.ts`, same field names.

**Interfaces, produced:** item `core.accounts`, "Accounts", order 20, in place of `core.teams`, so its address is `/admin/accounts`. `TeamActions` and `ChangePlan` take `account: { slug: string; name: string; status: TeamState; plan_key: string }` instead of `team`.

- [ ] **Step 1: Write the failing tests** in `accounts.test.tsx`: the ones of `teams.test.tsx` for approve, reject, suspend, reactivate and plans, on `openAdmin("accounts")` and the table "Accounts"; and:
  - each row shows owner, people, projects, last sign-in; one without an owner says "No owner yet"; the name leads to `/admin/accounts/harbor-cafe`.
  - typing "ana" in "Search accounts" leaves the ones whose name, short name or owner fits; nothing found says "No account fits “xyz”."
  - "New account" asks for name, plan and the owner's email; making it sends `POST /admin/accounts`, then shows the link once with the console's own origin, the text "It works once, for 14 days, and isn't shown again. If it's lost, make a new one on the account's page." and a copy button; Done refreshes.
  - a refusal (409, 422) shows its words in the form and keeps what was typed.
  - without plans the form has no Plan and still works.
  - `/admin/teams` and `/classic`'s `/tenants` lead to `/admin/accounts`.
- [ ] **Step 2:** `pnpm -s vitest run --maxWorkers=1 src/plugins/core/platform src/lib/classic.test.ts src/lib/moved.test.ts`. Expected: the new ones fail.
- [ ] **Step 3:** Implement. On a phone a row shows name, state and owner, the rest below. Regenerate the manifests with `UPDATE_SNAPSHOTS=1 pytest tests/test_plugin_manifests.py`. The sample has an account without an owner, and one with an owner who never signed in.
- [ ] **Step 4:** Run the same, then `pnpm -s typecheck` and `pnpm -s lint`. Expected: pass.
- [ ] **Step 5:** Commit `feat(console): accounts with their owners, and a new one`.

### Task 5: The page of one account, and owners in Members

**Files:** Create `account-page.tsx`, `account-people.tsx`, `account-page.test.tsx`, `app/(console)/admin/accounts/[slug]/page.tsx`, `components/settings/admin-page.tsx`. Modify `plugins/registry.ts`, `admin/[section]/page.tsx`, `members-manager.tsx`, `contract/team.ts`, `activity-words.ts`, their tests.

**Interfaces, produced:** `AdminPage({ section, rest })` holds what `admin/[section]/page.tsx` does now, and both addresses use it, as `SettingsPage` does for plugins. Screens of `admin_sections` take `{ rest?: string }`. `GIVABLE_ROLES = ["owner", "admin", "member"]` beside `ROLES`.

- [ ] **Step 1: Write the failing tests:**
  - the page shows the owner and their last sign-in, use as "Apps 1 of 5", "Domains 2 of 10", "Mailboxes Unknown" for `null`, and "Apps 3" without a limit; people with role and "Second step on" or "off"; projects with address and state, and "Last deployment failed" when the newest one did.
  - Change plan and the steps for its state are at the top. "Open this account" isn't there: it comes with step 3.
  - an account without an owner says "No owner yet" with "Make a link for its owner"; one whose owner hasn't used the link says until when it works, with "Make a new link", which asks first: "The old link stops working."
  - making somebody an owner asks first: "Ana can then do everything in Harbor Cafe, also remove other owners." The last owner's role can't be changed, and says why.
  - an address that doesn't exist: "There is no account here." with a way back. An owner sees "Only platform admins can open this page." and nothing is asked of the backend.
  - Members: an owner can choose Owner for another person, with the same question; another owner's role can be changed while there are two; one's own role stays fixed; the invitation offers no Owner.
  - Activity has words for `account.create`: "made this account".
- [ ] **Step 2:** Run `src/plugins/core`. Expected: the new ones fail.
- [ ] **Step 3:** Implement with the present `Table`, `Badge`, `ConfirmDialog`, `ShownOnce`. The page has one `<h2>` with the account's name under Platform admin's, and a link "Accounts" above it.
- [ ] **Step 4:** Add "Platform accounts" and "Platform account" to `e2e/quality.spec.ts` in place of "Platform teams", so both are checked on phone and desktop, light and dark, for accessibility. Run that file with `-g "Platform account"`. Expected: pass.
- [ ] **Step 5:** `pnpm -s typecheck`, `pnpm -s lint`, all of vitest. Look at both pages in the browser, phone and desktop, light and dark.
- [ ] **Step 6:** Commit `feat(console): a page for each account`.

### Task 6: Proof against the real backend, documents, review

**Files:** Modify `apps/console/e2e-real/{accounts,platform}.spec.ts`, `docs/OPERATIONS.md`, `docs/architecture/roadmap.md`, `CLAUDE.md`, `apps/console/README.md`. Create the next free decision in `.torsor/architecture/decisions/` ("Accounts for platform admins, teams for their people").

- [ ] **Step 1: Write the browser test** `a platform admin makes an account and its owner starts in it`: sign in as platform admin, New account, copy the link, open it in another browser, choose name and password, land on Projects; the owner invites a member and makes them an owner; back at the platform admin, the account's page has two owners. In `platform.spec.ts` "Teams" becomes "Accounts".
- [ ] **Step 2:** `pnpm --dir apps/console test:real`. Expected: all pass. It needs about 3 GB free on the disk; with less, it runs on GitHub, and the report says so.
- [ ] **Step 3:** Documents: how to make an account, give one an owner back, and that a link can't be read again.
- [ ] **Step 4:** All checks, with their numbers in the report: `.venv/bin/ruff check .`; all of `.venv/bin/python -m pytest -q`; `pnpm console:check`; `pnpm web:check`; `pnpm --dir apps/console test:e2e`.
- [ ] **Step 5:** Commit `docs: accounts`.
- [ ] **Step 6:** Fresh review of the whole branch from `b1018f1`, with who may call what, the link, and the last owner looked at first. Fix what matters, each with a test that failed before.

## After this plan, each with the owner's yes

A pull request once 75 and the map are merged; its merge; a deployment. Then the plan for step 2, or the root helper and the list of all sites from the Migration Center, which needs only this step.

## Calls made while writing this

- The account's page counts apps against the plan, not projects as in the design's sketch: a plan limits apps, and has no limit for projects.
- A lost link is replaced on the account's page by a new one. The design says only that it is shown once.
- `/admin/teams` leads to `/admin/accounts`, so old bookmarks work.
- Somebody who was removed can't be made an owner.
