# The panel sends email (step 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The panel can send email through an SMTP server that a platform admin sets up, and uses it for forgotten passwords, invitations, account approval and notices about one's own account.

**Architecture:** Code never sends directly: it writes a row to an outbox in the caller's transaction, and one sending round (beside the scheduler, and kicked after a commit) delivers with Python's `smtplib` in a thread. Settings live in one database row with the password encrypted. A new core module `panel_mail` holds the admin routes; forgot/reset live in `AuthService` and the `/auth` routes.

**Tech Stack:** FastAPI, async SQLAlchemy, Alembic, stdlib `smtplib`/`email` (no new dependency); Next.js console; argparse CLI.

**Spec:** `docs/superpowers/specs/2026-12-27-panel-email-design.md`

## Global Constraints

- Branch `panel-email`, from `origin/main`. Local commits only. No push, pull request, merge or deploy.
- No test talks to a mail server or the network. The sender is `app.services.outbox.deliver`, which tests replace.
- No new Python or JavaScript dependency.
- Every message: plain text, English, at most one link, no HTML. No header value may hold `\r` or `\n`.
- A password, a reset token or a message's text is never in an answer, a log line or the audit log.
- The SMTP password is write-only: no answer returns it. `none` security only for `localhost`, `127.0.0.1`, `::1`.
- A name that people chose is passed through `mail_texts.plain_name` (60 characters, no web addresses) before it is in a message.
- An action never fails because mail could not be queued or sent.
- Interface text: plain words, sentence case, no em dashes; "account" or "team", never "tenant".
- Handlers stay thin. New `/api/v1` routes are sorted in `tests/test_plugin_guards.py`; `UPDATE_SNAPSHOTS=1 pytest tests/test_openapi_snapshot.py` and `tests/test_plugin_manifests.py` after routes or manifests change.
- Tests: `.venv/bin/python -m pytest -q -p no:cacheprovider <files> </dev/null`, one pytest at a time, always naming files. Console: in `apps/console`, `pnpm -s vitest run <files>`, `pnpm -s typecheck`, `pnpm -s eslint .`.
- Migration: file `alembic/versions/0030_panel_email.py`, `down_revision = "0026_unfinished_installs"`. (0027 and 0028 are on branches not merged yet, 0029 is promised. Whoever merges re-points `down_revision` at the head of that day.) Every step guarded, because `create_all` may have made the table already; `downgrade()` must work on a `create_all` database (`tests/test_alembic.py:157`).

## Review Focus

1. The mail server hangs for the full 15 seconds while twenty messages wait: other requests answer as usual, rounds don't pile up, and each message is tried once per round.
2. The same address typed with capitals or spaces in "forgot": one person, one limit, one answer.
3. One reset link posted twice at the same moment: one works, the other gets "This link doesn't work any more."
4. A person is switched off, or loses their password to SSO, between asking and using the link: the link doesn't work.
5. Settings saved with the password field empty keep the kept password; a test message that fails shows the server's words and never the password.

---

### Task 1: The outbox and sending

**Files:**
- Create: `app/models/panel_mail.py`, `alembic/versions/0030_panel_email.py`, `app/services/outbox.py`, `app/services/mail_texts.py`, `tests/mail_outbox.py`, `tests/test_outbox.py`
- Modify: `app/models/__init__.py`, `app/models/admin.py` (`has_password`), `app/config.py` + `.env.example` (`console_url`), `app/services/scheduler.py`, `app/main.py`, `tests/test_scheduler.py` (the list of rounds replaced by `_nothing`)

**Interfaces (Produces):**

```python
# app/models/panel_mail.py
class PanelMail(Base):        # table panel_mail, one row, id = "panel"
    id, host, port (int, 587), security ("starttls"|"tls"|"none"), username, password_enc,
    from_address, from_name, reply_to, enabled (bool), updated_at
class OutgoingMail(Base):     # table outgoing_mail
    id, tenant_id (nullable, index), to_address, kind (String 40), subject, body_enc (Text),
    status ("queued"|"sent"|"failed", index), tries (int), next_try_at, give_up_at,
    last_error (String 300), created_at, sent_at
class PasswordReset(Base):    # table password_resets
    id, admin_id (index), token_hash (String 64, unique), expires_at, used_at, created_at
# app/models/admin.py
has_password: Mapped[bool]    # default True, server_default true

# app/config.py
console_url: str = ""         # CONSOLE_URL; trailing slash stripped like base_url

# app/services/mail_texts.py
def plain_name(name: str) -> str
def test_message() -> tuple[str, str]                     # (subject, body); later tasks add theirs here

# app/services/outbox.py
WAITS = (1, 5, 15, 60)        # minutes
class SendFailed(Exception): ...      # str() is the server's short answer
class BadHeader(ValueError): ...
def console_link(path: str) -> str | None                 # None without console_url
def build(settings: PanelMail, to: str, subject: str, body: str) -> EmailMessage   # raises BadHeader
def deliver(settings: PanelMail, password: str, message: EmailMessage) -> None     # smtplib, 15 s; raises SendFailed
class Outbox:
    def __init__(self, session: AsyncSession) -> None
    async def settings(self) -> PanelMail | None
    async def is_on(self) -> bool            # enabled, host, from_address, a readable password or none needed, console_url
    async def put(self, kind: str, to: str, text: tuple[str, str], *, tenant_id: str | None = None,
                  give_up_after: timedelta = timedelta(days=1)) -> OutgoingMail
async def send_due(now: datetime | None = None) -> int    # how many were sent; one round at a time
def start() -> None; async def stop() -> None             # kicks are on between the two
```

`put` only adds the row (body encrypted with `app/services/secrets.py`) and arranges a kick: a one-time `after_commit` listener on the session's sync session that starts `send_due()` as a task, only between `start()` and `stop()`. `send_due` holds a module lock (a second call returns 0 at once), takes `queued` rows whose `next_try_at` has come, oldest first, gives up those past `give_up_at` (status `failed`, body erased), and while sending is off does only that. A failure sets `last_error`, `tries += 1`, `next_try_at = now + WAITS[min(tries, 4) - 1]`. A body that can't be decrypted is given up with "The text can't be read any more." A sent row loses its body. Rows older than 30 days are deleted. `deliver` runs through `asyncio.to_thread`. The scheduler's loop starts `send_due()` once a minute the way `_uptime_round` is started (never two at once); `app/main.py` calls `outbox.start()` where the scheduler starts and `outbox.stop()` where it stops.

`tests/mail_outbox.py`: fixture `post(monkeypatch)` that saves working settings (`console_url = "https://console.test"`), replaces `outbox.deliver` with a recorder, and returns an object with `.sent` (list of `EmailMessage`), `.fail(text)` (next deliveries raise `SendFailed(text)`), `.run(now=None)` (runs `send_due`) and `.queued()` (rows).

- [ ] **Step 1: Write the failing tests** in `tests/test_outbox.py`:
  - `test_a_message_is_sent_and_its_text_is_erased`: `put`, `run()` → one in `.sent` with `To`, `Subject`, `From: "Panel" <no-reply@host.test>`, `Auto-Submitted: auto-generated`, a `Message-ID` ending `@host.test>`; row `sent`, `body_enc == ""`.
  - `test_what_was_rolled_back_is_never_sent`: `put` inside a `session_scope` that raises → `run()` sends nothing.
  - `test_a_failure_waits_longer_each_time_and_gives_up`: `.fail("451 try later")`; runs at +0, +1, +6, +21, +81 minutes try once each (not earlier); `last_error == "451 try later"`; after `give_up_at` status `failed`, body erased, nothing more is tried.
  - `test_nothing_is_sent_while_sending_is_off_but_old_messages_are_given_up`.
  - `test_a_line_break_in_a_header_is_refused`: `build(..., subject="Hi\r\nBcc: x@y")` raises `BadHeader`; same for `to` and `from_name`.
  - `test_two_rounds_at_once_send_each_message_once` (Review focus 1): `deliver` replaced by one that sleeps 0.05 s; `asyncio.gather(send_due(), send_due())` with 3 queued → 3 deliveries.
  - `test_text_that_cant_be_read_is_given_up`: row with `body_enc="x"`.
  - `test_plain_name`: `plain_name("Acme https://evil.example now " + "a" * 80)` has no "evil", no "http", length ≤ 60, no line breaks; `plain_name("www.x.io")` is `""`.
  - `test_old_rows_are_deleted_after_thirty_days`.
  - in `tests/test_scheduler.py`: `test_the_loop_sends_mail_every_minute` with the `loop` fixture.
- [ ] **Step 2:** Run `tests/test_outbox.py tests/test_scheduler.py`. Expected: FAIL (no module `app.services.outbox`).
- [ ] **Step 3:** Write the models, the migration (three tables and the column; `has_password` false for admins and members, not owners, of teams whose `TenantSSOConfig.enabled` is true), the setting, `mail_texts.py`, `outbox.py`, the scheduler round and the fixture.
- [ ] **Step 4:** Run `tests/test_outbox.py tests/test_scheduler.py tests/test_alembic.py`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: an outbox, and sending through an SMTP server`.

### Task 2: Setting it up: API, CLI

**Files:**
- Create: `app/modules/panel_mail/{__init__,plugin,routes,service,schemas}.py`, `tests/test_panel_mail_api.py`
- Modify: `app/modules/__init__.py`, `tests/test_plugin_guards.py:59` (`plugins|accounts|mail`), `tetra_cli/client.py`, `tetra_cli/cli.py`, `tests/test_cli.py`, `tests/test_mcp.py`, snapshots

**Interfaces:**
- Consumes: `Outbox`, `build`, `deliver`, `SendFailed`, `mail_texts.test_message` (Task 1).
- Produces: plugin key `panel-mail` (`core=True`), `admin_sections=(Item("panel-mail.email", "Email", 58),)`.
  Routes, platform admins only (`require_platform_admin`), prefix `/api/v1/admin/mail`:
  - `GET ""` → `MailSetup`: `host, port, security, username, has_password, password_readable, from_address, from_name, reply_to, enabled, console_url, ready` (`ready` = `Outbox.is_on()`).
  - `PUT ""` body `MailSetupIn` (the same without the computed ones, plus `password: str = ""`; empty keeps the kept one) → `MailSetup`. 400 with plain words for: an address without `@`, `none` with another machine, a port outside 1 to 65535, a line break anywhere. Audit `mail.setup` (no values).
  - `POST "/test"` → `{"sent": bool, "answer": str}`: builds and delivers now to the admin's own address, not through the outbox. `answer` is `"Sent"` or the server's words.
  - `GET "/messages"` → `{"messages": [{id, created_at, to_address, kind, status, tries, last_error}]}`, newest 50.
  CLI: `tetra panel-mail show|set|test|log`; `set` takes `--host --port --security --user --from --name --reply-to --on/--off` and `--password` as a flag without a value that asks with `getpass.getpass("SMTP password: ")`. Client methods `panel_mail()`, `set_panel_mail(body)`, `test_panel_mail()`, `panel_mail_log()`.

- [ ] **Step 1: Write the failing tests** in `tests/test_panel_mail_api.py` (people from `tests/plugin_people.seed_people`):
  - `test_only_platform_admins_reach_it`: owner gets 403 on all four, no sign-in 401.
  - `test_the_password_is_kept_and_never_given_back`: PUT with `password="s3cret-smtp"`; the text of every later answer (GET, PUT, test, messages) lacks it; `has_password` true; the row's `password_enc` isn't the plain text.
  - `test_an_empty_password_keeps_the_kept_one` (Review focus 5): PUT again with another host and `password=""`, then `/test` → the recorder got the first password.
  - `test_a_test_message_says_what_the_server_said`: recorder raising `SendFailed("535 authentication failed")` → `{"sent": false, "answer": "535 authentication failed"}`; success → `"Sent"`, to the admin's address.
  - `test_plain_sending_only_to_this_machine`: `security="none"`, `host="mail.example"` → 400; `host="localhost"` → 200.
  - `test_a_password_that_cant_be_read_is_said`: row with `password_enc="x"` → `has_password` true, `password_readable` false, `ready` false.
  - `test_the_list_shows_no_text`: after a `put` and a failed round: keys exactly as above.
  - `tests/test_cli.py`: `test_panel_mail_set_asks_for_the_password_on_the_terminal` (asked body holds the typed password; `--password x` as a value is an argparse error), `test_panel_mail_show_test_and_log`.
  - `tests/test_mcp.py`: no tool name contains `panel_mail` or `admin_mail`.
- [ ] **Step 2:** Run those three files. Expected: FAIL (404s, unknown command).
- [ ] **Step 3:** Write the module, the CLI and client; sort the routes; update both snapshots.
- [ ] **Step 4:** Run `tests/test_panel_mail_api.py tests/test_cli.py tests/test_mcp.py tests/test_plugin_guards.py tests/test_openapi_snapshot.py tests/test_plugin_manifests.py`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: platform admins set up the panel's email`.

### Task 3: A forgotten password, and notices about one's own account

**Files:**
- Create: `tests/test_forgot_password.py`, `tests/test_account_notices.py`
- Modify: `app/modules/auth/service.py`, `app/api/routes.py` (three routes beside `/auth/login`), `app/api/contracts.py`, `app/modules/sso/service.py:258` (`has_password=False`), `app/services/mail_texts.py`, `tetra_cli/cli.py` (`cmd_login`), snapshot

**Interfaces:**
- Consumes: `Outbox.put`, `Outbox.is_on`, `console_link`, `PasswordReset`, `AdminUser.has_password`.
- Produces, in `AuthService`:
  ```python
  class LinkGone(Exception): ...
  async def forgot(self, email: str) -> None          # never raises for an unknown address
  async def reset_password(self, token: str, new_password: str) -> AdminUser   # LinkGone, ValueError
  ```
  `mail_texts`: `reset_link(link)`, `password_changed(when, *, keys_ended: bool)`, `address_changed(when, new)`, `second_step(when, on: bool)`.
  Routes (no sign-in): `GET /auth/ways` → `{"forgot": bool}`; `POST /auth/forgot` `{email}` → always `{"ok": true}`; `POST /auth/reset` `{token, password}` → `{"ok": true}`, 400 `"This link doesn't work any more. Ask for a new one."`, 400 with the password rule's words.

`/auth/forgot` answers first and works afterwards: the handler returns a `JSONResponse` whose `background` is a Starlette `BackgroundTask` that opens `session_scope()` and calls `forgot`. The per-address limit (5 an hour, key `forgot:<host>`) is checked in the handler; over it the same answer goes out with no task. `forgot`: normalize; the person must exist, be active and have `has_password`; fewer than 3 `password_resets` rows of theirs in the last hour; `console_link` not `None`; then a row (SHA-256 of 32 random bytes, one hour) and `put("reset", …, give_up_after=1 hour)` with the link `<console>/auth/reset#<token>`. `reset_password`: one `UPDATE password_resets SET used_at = now WHERE token_hash = … AND used_at IS NULL AND expires_at > now`, and only a row count of 1 goes on (Review focus 3); the person must still be active and have `has_password` (focus 4); `validate_password`; new hash; all other live links of the person marked used; both kinds of keys revoked as `team/service.py:233` does; `AuditEvent(tenant_id, actor_email=email, action="auth.password_reset", target=email)`; notice with `keys_ended=True`. `/auth/reset` allows 10 tries an hour per address of the internet (429 over it). Notices are queued inside `update_profile` (address changed: to the old and the new address), `change_password`, `enable_totp`, `disable_totp`, kinds `notice.password`, `notice.address`, `notice.second_step`. `cmd_login`: on a wrong password also prints "Forgot it? Open the panel's sign-in page and choose Forgot your password."

- [ ] **Step 1: Write the failing tests.** `tests/test_forgot_password.py` (fixture `post`, people from `seed_people`, `come_from` from `tests/test_sign_in_limits.py`):
  - `test_the_answer_is_the_same_whether_or_not_the_address_has_an_account`: status and body equal for `owner@acme.example` and `nobody@nowhere.example`; one message queued, to the owner.
  - `test_the_link_sets_a_new_password_once`: token from the message's body after `#`; reset → sign-in with the new password works, with the old one fails; the same token again → 400 with the sentence above.
  - `test_a_link_ends_after_an_hour` (row's `expires_at` moved back).
  - `test_a_reset_ends_sessions_and_keys`: a bearer token from before gets 401; an API key and an MCP key of the person are `revoked`; another person's key is not.
  - `test_capitals_and_spaces_are_the_same_address` (focus 2): `" Owner@ACME.example "` three times, then a fourth → 3 messages in all.
  - `test_five_requests_an_hour_from_one_address_of_the_internet`: the sixth queues nothing and answers the same.
  - `test_a_new_request_leaves_the_older_link_working`.
  - `test_one_link_posted_twice_at_once_works_once` (focus 3): two `reset_password` calls on two sessions with `asyncio.gather` → exactly one `LinkGone`.
  - `test_no_link_for_a_person_without_a_password_or_switched_off` (focus 4): `has_password=False` → nothing queued; and a person switched off after asking → reset 400.
  - `test_people_made_by_sso_have_no_password`: in `tests/test_sso_api.py`'s way, the provisioned person has `has_password is False`.
  - `test_the_second_step_stays`: with 2FA on, after a reset sign-in still answers `2fa_required`.
  - `test_ways_says_whether_forgot_works`: false before setup, true with `post`.
  - `test_nothing_secret_is_logged` (`caplog` at DEBUG over forgot and reset: no token, no password).
  - `test_the_reset_is_in_the_audit_log_without_the_token`.
  `tests/test_account_notices.py`: `test_a_changed_password_is_told`, `test_a_changed_address_is_told_to_the_old_and_the_new_one`, `test_the_second_step_switched_on_and_off_is_told`, `test_the_classic_panel_tells_too` (classic `POST /account/password` with CSRF), `test_accepting_an_invitation_tells_nothing`.
- [ ] **Step 2:** Run the two files. Expected: FAIL (404 for `/auth/forgot`).
- [ ] **Step 3:** Write the service methods, texts, routes and the SSO line; update the OpenAPI snapshot.
- [ ] **Step 4:** Run `tests/test_forgot_password.py tests/test_account_notices.py tests/test_account.py tests/test_two_factor.py tests/test_sso_api.py tests/test_sign_in_limits.py tests/test_cli.py tests/test_openapi_snapshot.py tests/test_plugin_guards.py`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: a way back from a forgotten password, and notices about one's own account`.

### Task 4: Invitations and accounts

**Files:**
- Create: `app/services/people.py`, `tests/test_mail_to_people.py`
- Modify: `app/modules/team/service.py` (`create_invite`), `app/api/routes.py` (invite answer, sign-up, approve, reject), `app/api/contracts.py:1400`, `app/modules/platform_accounts/{service,schemas}.py`, `app/services/mail_texts.py`, `tetra_cli/cli.py` (`_print_link`, `_print_owner_link`), `tests/test_cli.py`, snapshot

**Interfaces:**
- Consumes: `Outbox`, `console_link`, `plain_name`.
- Produces:
  ```python
  # app/services/people.py
  async def owners_of(session, tenant_id: str) -> list[AdminUser]       # active, role owner
  async def platform_admins(session) -> list[AdminUser]                 # active
  # TeamService
  async def create_invite(...) -> tuple[TenantInvite, str]              # unchanged; sets self.emailed: bool
  ```
  `InviteCreateResponse.emailed: bool`, `OwnerLink.emailed: bool`. Texts: `invitation(team, inviter, link, days)`, `owner_invitation(account, link, days)`, `account_waits(name, link)`, `account_ready(name, link)`, `account_refused(name)`. Kinds `invite`, `owner_link`, `signup.waiting`, `account.ready`, `account.refused`.

`create_invite` queues the message when `Outbox.is_on()`, with the link `<console>/auth/accept-invite?token=…`. For a team's invitation it first counts `outgoing_mail` rows of that team with kind `invite` in the last hour: at 20 nothing is queued and `emailed` is false. Sign-up queues one `signup.waiting` for each platform admin (link `<console>/admin/accounts`), only when a new account was really made. Approve queues `account.ready` to `owners_of` (link `<console>/auth/login`); reject queues `account.refused`. The CLI prints "An invitation is on its way to <email>." above the link when `emailed`.

- [ ] **Step 1: Write the failing tests** in `tests/test_mail_to_people.py` (fixture `post`; helpers from `tests/test_team_api.py`, `tests/test_platform_accounts.py`, `tests/test_tenant_lifecycle.py`):
  - `test_an_invitation_arrives_with_the_same_link`: `emailed` true; the body holds `https://console.test` + the answer's `accept_url`; the token accepts.
  - `test_without_setup_the_invitation_is_made_and_says_so`: no `post` → 200, `emailed` false, nothing queued.
  - `test_a_teams_name_cant_carry_a_web_address`: team renamed to `"Win at https://evil.example"` → no "evil" in subject or body.
  - `test_twenty_invitations_an_hour`: the 21st answers 200 with `emailed` false; an owner link of a platform admin for that account still mails.
  - `test_an_owners_link_arrives`: both `make` and `owner-link`.
  - `test_a_new_account_is_told_to_every_platform_admin_once`; a second sign-up with the same address queues nothing.
  - `test_approval_and_refusal_are_told_to_the_owners`: ready has a link to `/auth/login`; refused has no link.
  - `test_mail_that_cant_be_queued_doesnt_stop_the_invitation`: `Outbox.put` replaced by one that raises → 200, `emailed` false.
  - `tests/test_cli.py`: extend `test_an_invitation_is_a_link_that_can_be_sent` with `emailed: True` → the line above.
- [ ] **Step 2:** Run `tests/test_mail_to_people.py tests/test_cli.py`. Expected: FAIL (`emailed` missing).
- [ ] **Step 3:** Write it; update the OpenAPI snapshot.
- [ ] **Step 4:** Run `tests/test_mail_to_people.py tests/test_team_api.py tests/test_team_owners.py tests/test_invite_saved.py tests/test_platform_accounts.py tests/test_tenant_lifecycle.py tests/test_signup.py tests/test_cli.py tests/test_openapi_snapshot.py`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: invitations arrive, and accounts are told what was decided`.

### Task 5: The console

**Files:**
- Create: `apps/console/src/plugins/panel-mail/{index.ts,email-screen.tsx,email-form.tsx,email-screen.test.tsx}`, `src/contract/panel-mail.ts`, `src/sample/panel-mail.ts`, `src/app/auth/forgot/page.tsx`, `src/app/auth/reset/page.tsx`, `src/components/auth/{forgot-form,reset-form}.tsx` with tests, `src/app/api/session/forgot/route.ts`, `src/app/api/session/reset/route.ts`, `src/app/api/session/forgot.test.ts`
- Modify: `src/plugins/registry.ts`, `src/sample/{backend.ts,team.ts,accounts.ts,store.ts}`, `src/app/auth/login/page.tsx`, `src/app/auth/pages.test.tsx`, `src/contract/{team,accounts}.ts`, `src/plugins/core/members-manager.tsx`, `src/plugins/core/platform/owner-link-shown.tsx` and their tests, `e2e/quality.spec.ts` (page list), `apps/console/README.md`

**Interfaces:**
- Consumes: the endpoints of Tasks 2 to 4, exactly as named there.
- Produces: types `MailSetup`, `MailSetupInput`, `MailMessage`; the sample answers `GET|PUT admin/mail`, `POST admin/mail/test` (says "Sent"), `GET admin/mail/messages`, `GET auth/ways` (`forgot: true`), `POST auth/forgot`, `POST auth/reset` (token `sample-reset` works once), and `emailed: true` on invitations and owner links.

Screens:
- **Email** (`/admin/email`): the form with Server, Port, Security (STARTTLS, TLS, None), User name, Password (`type="password"`, `autocomplete="new-password"`, placeholder empty; under it "A password is kept. Type a new one to change it." when one is kept, or "The password can't be read any more. Type it again." as an alert), From address, From name, Reply-to, a switch "Send email", Save. A note when `console_url` is empty: "Set CONSOLE_URL on the server. Without it, messages with a link aren't sent." A button "Send a test message" that toasts "Sent to <address>" or shows the server's words as an alert. Under it "Last messages": When, To, What, State, with the error under a failed one; empty: "Nothing was sent yet."
- **Sign-in**: under the form, "Forgot your password?" to `/auth/forgot`, only when `askWithoutSession("/auth/ways")` says so (a failed call hides it).
- **/auth/forgot**: one field and "Send the link"; afterwards the form is replaced by "If this address has an account, a link is on its way. It works for one hour." for every answer below 500.
- **/auth/reset**: a client form that reads `location.hash`, removes it from the address with `history.replaceState`, asks for the new password twice, posts to `/api/session/reset`; on success "Your password is changed." with a link "Sign in"; shows the backend's words on 400; without a hash shows the "doesn't work any more" sentence and a link to `/auth/forgot`.
- Route handlers: same-origin check as `register/route.ts`, then `callBackend` with `X-Forwarded-For`; `forgot` always answers `{ok: true}` below 500.
- Invitations: when `emailed`, `ShownOnce`'s title is "An invitation is on its way to <email>" and its text starts "You can also send this link yourself."; the same in `OwnerLinkShown`.

- [ ] **Step 1: Write the failing tests:** `email-screen.test.tsx` (`shows what is set up and never a password`, `saves without a password when none was typed` → body has `password: ""`, `says what the server said when a test fails`, `says that the password must be typed again`, `lists the last messages with the error of a failed one`, `platform admins only`); `forgot-form.test.tsx` (`says the same for every address`, also for a 404 answer); `reset-form.test.tsx` (`takes the token from the address and removes it from there`, `two passwords must match`, `shows the backend's words`, `without a token it leads to asking again`); `forgot.test.ts` (`refuses other sites`, `passes the visitor's address on`); `pages.test.tsx` (`sign-in offers the way back only when email is set up`); extend `team-screens.test.tsx` and `account-page.test.tsx` (`says that the invitation is on its way`).
- [ ] **Step 2:** Run those files with vitest. Expected: FAIL (modules missing).
- [ ] **Step 3:** Write the screens, handlers, types and sample answers; add `panel-mail` to `registry.ts`; add `/admin/email`, `/auth/forgot` and `/auth/reset#sample-reset` to the list in `e2e/quality.spec.ts`.
- [ ] **Step 4:** Run the same files plus `src/plugins/registry.test.ts src/sample`, then `pnpm -s typecheck` and `pnpm -s eslint .`. Expected: PASS, no output from the last two.
- [ ] **Step 5:** Look at the three pages in the sample console (`preview_start console-sample`), wide and narrow, and send a test message there.
- [ ] **Step 6:** Commit: `feat(console): email setup for platform admins, and a way back from a forgotten password`.

### Task 6: Written down

**Files:**
- Create: `.torsor/architecture/decisions/0030-the-panel-sends-email-through-an-outbox.md`
- Modify: `docs/OPERATIONS.md` (new section "Email from the panel": the mailbox to make, `CONSOLE_URL`, what the Email section shows, what happens after `APP_SECRET` changes), `CLAUDE.md` (the CLI line, `panel_mail` in the core's modules, `outbox`), `.env.example`, `apps/console/README.md` (Email among Platform admin's sections)

- [ ] **Step 1:** Write them, in the style of their neighbours. No live address, name or count of the server in any of them.
- [ ] **Step 2:** Run the whole checks: `ruff check .`; the whole backend suite (in parts at the same time, from copies); `pnpm console:check`; `pnpm --dir apps/console exec playwright test e2e/quality.spec.ts`. Expected: all pass.
- [ ] **Step 3:** Commit: `docs: email from the panel`.
