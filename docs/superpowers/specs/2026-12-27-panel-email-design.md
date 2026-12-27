# The panel sends email

Status: draft, waits for the owner's approval.

## Why

The panel can't send a message to anybody. So a person who forgets a password is locked out, an invitation is a link
that somebody has to pass on by hand, a new account waits for approval and nobody is told, and a failed deployment or
backup reaches only teams that set up a webhook. A review of the whole panel (2026-12-27) named this as what most
stands between it and daily use, because the other notices all need it.

## Goals

1. A platform admin sets up sending in Platform admin, and sees at once whether it works.
2. A message that can't be sent now is sent later. Nothing that a person did fails because the mail server is silent.
3. A forgotten password has a way back that doesn't tell anybody which addresses have an account.
4. Invitations arrive. New accounts are told to those who approve them, and the answer is told to the customer.
5. A person is told when their password, their sign-in address or their second step was changed.

## Not in this design

- Alerts by email (failed deployment, app down, failed backup). That is step 2, with its own plan: it adds email as a
  way of `NotificationService.dispatch`, for the team's owners, with a switch for each person in their profile.
- Proving an address at sign-up. Step 3.
- A sender of their own for each reseller. The outbox keeps the team of each message so that this can come later.
- HTML messages, pictures, tracking of opens or clicks, newsletters. Never.
- Mail to the mailboxes of customers' customers. The panel writes only to people who have an account in it.

## What would make it a failure

- Somebody can find out whether an address has an account, from an answer or from how long it took.
- A password, or anything that signs a person in for good, is ever in a message or in a log.
- A team can use the panel to send its own words to strangers.
- An invitation or an approval fails because sending failed.

## Approaches

- **A. The shared Mailcow, set in `.env`.** Least work. Every change needs the server, and there is no way to try it.
- **B. An outside sending service over its API.** Best delivery. A third party, a cost, and against building the
  hosting from our own services.
- **C. Any SMTP server, set up in Platform admin.** The same mechanism as A, but the owner types the server and its
  password into the panel, the password is kept encrypted, and a button sends a test message. It points at the shared
  Mailcow first.

The owner chose **C**.

## How it works

### Sending

- Python's own `smtplib` and `email`, run off the event loop with `asyncio.to_thread`. No new dependency.
- Security is one of `starttls` (port 587, the default), `tls` (465) or `none`. `none` is refused unless the server
  is this machine (`localhost`, `127.0.0.1`, `::1`), since it would send the password in the clear.
- 15 seconds for one try, and one try at a time for the whole panel.
- Every message is plain text, in English, with at most one link. Headers: `From` (name and address from the
  settings), `Reply-To` when set, `Date`, `Message-ID` on the sender's domain, `Auto-Submitted: auto-generated`.
- No value that goes into a header may hold a line break. Such a message is refused before anything is sent.

### Settings

One row, table `panel_mail`: `host`, `port`, `security`, `username`, `password_enc`, `from_address`, `from_name`,
`reply_to`, `enabled`, `updated_at`. The password is encrypted with `app/services/secrets.py`, is written only, and
never leaves the backend: a read says only whether one is kept. If it can't be read any more (after `APP_SECRET`
changed), the Email section says "The password can't be read any more. Type it again.", and waiting messages whose
text can't be read are given up with that as their error.

Links in messages start with the console's address. Today's links are relative, and `base_url` is the backend's. So
this adds the setting `console_url` (`CONSOLE_URL`), the same one that the sign-in of AI apps adds on its branch.
Without it no message with a link is queued, and the Email section says so.

### The outbox

Table `outgoing_mail`: `id`, `tenant_id` (may be empty), `to_address`, `kind`, `subject`, `body_enc`, `status`
(`queued`, `sent`, `failed`), `tries`, `next_try_at`, `give_up_at`, `last_error`, `created_at`, `sent_at`.

- Code never sends directly. It calls `Outbox(session).put(kind, to, subject, body, give_up_after=…)`, which only
  writes a row, in the same transaction as what caused it. So the action can't fail because of mail, and a message is
  never sent for something that was rolled back.
- A round beside the scheduler sends what is due once a minute. The scheduler can't be woken, so a route that queued
  something also starts the same sending as a background task after its answer. One sending runs at a time.
- A failure waits 1, 5, 15 and then 60 minutes. After `give_up_at` the row becomes `failed`, for good: one hour for
  a password link, a day for everything else, also for an invitation whose link lives longer and can be copied.
- The body is encrypted, because it may hold a link that works. It is erased when the message is sent or given up.
  Rows are deleted after 30 days.
- While sending isn't set up or is switched off, rows wait as `queued` and are given up as usual, so a link that has
  ended is never sent.
- `last_error` is the mail server's own short answer, cut to 300 characters.

### Forgotten password

- `POST /api/v1/auth/forgot` with `email`. The answer is always the same 200, and is given before any work on the
  address: the looking up and the `put` happen after the answer is on its way, so timing says nothing either.
- At most 5 requests an hour from one address of the internet (the limiter in memory that sign-up uses) and 3 an
  hour for one email address, counted from `password_resets`, so a restart doesn't forget it. Over the limit the
  answer is still the same, and nothing is sent.
- A message goes out only to a person who may sign in with a password today, whatever the state of their team: the
  rule is the one of sign-in. Nobody else gets anything.
- People who sign in through their company's sign-in (SSO) have no password of their own, and a reset would give them
  one that goes around it. A new column `admin_users.has_password` says so: false for people that SSO makes, true for
  everybody else. For people from before, it is set false for members and admins, not owners, of teams whose SSO is
  switched on. A person without a password gets no link.
- The link is `<console>/auth/reset#<token>`: 32 random bytes after the `#`, which browsers send to no server, so it
  is in no log. The page reads it and posts it. Table `password_resets` keeps the SHA-256, the person, `expires_at`
  (one hour) and `used_at`. A new request leaves older links alone, so a stranger can't cancel somebody's link; using
  one ends them all.
- `POST /api/v1/auth/reset` with `token` and `password`: checks the password rule, sets it, marks the link used, ends
  every session of that person (as a change of password in the profile does) and, unlike that, also all their API
  keys and the keys of their AI apps, since a reset is what follows a break-in. It writes `auth.password_reset` to the
  audit log and queues the notice "Your password was changed", which says that keys must be made again.
- At most 10 tries an hour from one address of the internet.
- A wrong, used or old link gets one answer: "This link doesn't work any more. Ask for a new one."
- The second step of sign-in is not touched. A person who has it still needs their code after a reset.
- Console: "Forgot your password?" under the sign-in form, `/auth/forgot` and `/auth/reset`. The first page says
  after sending: "If this address has an account, a link is on its way. It works for one hour." The link under the
  form is shown only when sending is set up. `/meta/capabilities` needs a sign-in, so a new public
  `GET /api/v1/auth/ways` says `{"forgot": true}` and nothing else.
- CLI: `tetra login` says where to go when a password is wrong. No reset from the terminal.

### Invitations and accounts

- Making an invitation queues a message to the invited person with the link that the answer already carries. The
  answer gains `emailed` (true when sending is set up), and the console then says "An invitation is on its way to
  ann@example.com" beside the link, which can still be copied.
- The same for an owner's link that a platform admin makes for an account.
- The text of an invitation holds the team's name and the inviter's address and nothing else that a team wrote. In
  every message, a name that people chose is cut to 60 characters, and anything in it that looks like a web address
  is left out.
- A team may cause 20 invitation messages an hour, counted from the outbox. Over that the invitation is still made,
  with `emailed: false`. Owner's links of platform admins aren't counted.
- Sign-up: each platform admin gets "A new account waits for approval", with a link to Accounts.
- Approving an account sends "Your account is ready" to its owners (every active person with that role), with a link
  to sign in. Refusing sends "Your account wasn't approved", without a reason.

### Notices about one's own account

To the person, at once, and for a changed address to the old address too: password changed, sign-in address changed,
second step switched on or off. Each says when, and what to do if it wasn't them (ask a platform admin). No link that
does anything. They are queued inside `AuthService`, where these changes are made, so that no way in is missed, the
classic panel's included. Accepting an invitation is not a change. What a platform admin does to a person gets no
notice in this step.

### Platform admin

A new section "Email" in Platform admin (`/admin/email`), from the manifest of `panel_mail`:

- The form: server, port, security, user name, password (a field that is empty when one is kept, with "A password is
  kept. Type a new one to change it."), from address, from name, reply-to, and a switch.
- "Send a test message" sends to the admin's own address now, not through the outbox, and shows the result in words:
  "Sent" or what the server answered.
- The last 50 messages: when, to whom, what kind, state, and the error of those that failed. Never the text. A
  failed one isn't sent again: the person asks again.

API, for platform admins only, beside their other routes: `GET` and `PUT /api/v1/admin/mail`,
`POST /api/v1/admin/mail/test`, `GET /api/v1/admin/mail/messages`.
CLI: `tetra panel-mail show|set|test|log`; `set` asks for the password on the terminal and never takes it as an
argument. The MCP server doesn't get these, as with other work of platform admins.

## Where the code goes

- `app/services/outbox.py`: `Outbox`, the texts' one home (`app/services/mail_texts.py`), and the sending round.
- `app/modules/panel_mail/`: the settings, their routes and the manifest's admin section. Part of the core.
- Forgot and reset: `app/modules/auth/` (service) and the `/auth` routes beside the others.
- Console: `src/plugins/core/platform/email-*.tsx`, `src/app/auth/forgot` and `reset`, and the sample backend
  answers the same endpoints.
- One Alembic migration for the three tables and the column, and one ADR, with the next free numbers when the work is merged.

## Tests

No test talks to a mail server: the sender is one function that tests replace. Tests cover at least: the same answer
and no message for an unknown address; the limits; a link works once and not after an hour; a reset ends other
sessions; a message for a rolled-back action is never sent; waiting and giving up; a line break in a header; `none`
refused for another machine; the password never in an answer or a log; a team's name with a web address in it.

## Left to the builder

The wording of each message within the rules above, the layout of the Email section, and the names of functions.

## For the owner, when it is deployed

Make a mailbox such as `no-reply@` in Mailcow, then type its server, user name and password into Platform admin,
Email, and press "Send a test message". The password is never sent in chat.
