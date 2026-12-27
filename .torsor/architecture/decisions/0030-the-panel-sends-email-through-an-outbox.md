---
type: decision
status: accepted
tags:
- adr
links:
- 0026-accounts-for-platform-admins-teams-for-their-people
created: '2026-12-27T00:00:00'
updated: '2026-12-27T00:00:00'
rules:
- id: tetra-mail-goes-through-the-outbox
  description: Code never sends email itself. It queues a message with `Outbox(session).tell` or `.put`
    (`app/services/outbox.py`), in its own transaction, with a text from `app/services/mail_texts.py`. Only the
    test message of Platform admin, Email is sent directly.
  severity: error
- id: tetra-mail-is-plain-and-cant-be-borrowed
  description: A message of the panel is plain text with at most one link. A name that people chose goes through
    `mail_texts.plain_name` before it is in one, and a notice about one's own account carries no link.
  severity: error
- id: tetra-smtp-password-never-leaves
  description: The SMTP password is written and never read back - not in an answer, a log line or the audit log. The
    panel's email setup is not exposed as an MCP tool.
  severity: error
---

# ADR 0030: The panel sends email through an outbox

## Context
The panel could not send email. A forgotten password meant asking a platform admin, an invitation was a link to pass on
by hand, and nobody was told that their account was approved or that their password had been changed.

## Decision
A platform admin sets up one SMTP server in Platform admin, Email (`app/modules/panel_mail/`, a part of the core, at
`/api/v1/admin/mail`). The settings are one row in the database, with the password encrypted like every other secret
(`app/services/secrets.py`). Sending uses Python's own `smtplib` in a thread: no new dependency.

Nothing sends directly. `Outbox.put` writes a row of `outgoing_mail` in the caller's transaction, so an action never
fails because of mail, and nothing is sent for what was rolled back. One round at a time delivers what waits: once a
minute beside the scheduler, and at once after a commit that queued something. A failure is tried again after 1, 5, 15
and 60 minutes, and given up after an hour for a password link and a day for the rest. The text of a message is
encrypted while it waits and erased when it is sent or given up. Rows are deleted after 30 days.

Links in messages start with `CONSOLE_URL`. Without it no message with a link is queued, and the sign-in page doesn't
offer "Forgot your password?".

A link for a new password carries 32 random bytes after a `#`, which no server sees; only their SHA-256 is kept. It
works once, for an hour. The answer to asking is always the same and goes out before the work, so neither the answer
nor its timing tells whether an address has an account. Using a link ends every sign-in and revokes every API key and
AI-app key of the person: whoever read the mailbox may have made some. The second step of sign-in stays as it was.
People whom a company's sign-in made (`has_password` false) get no link.

## Consequences
- A message can be late by a minute, or by an hour when the mail server is down. A link that is given up is asked for
  again.
- Email is the way into every account now. The mailbox of a platform admin deserves a second step of its own.
- Alerts by email (a failed deploy, an app that is down, a failed backup) and proving an address at sign-up come later,
  on top of the same outbox.
- A team's own sender address is not built: `outgoing_mail.tenant_id` is kept for it.
