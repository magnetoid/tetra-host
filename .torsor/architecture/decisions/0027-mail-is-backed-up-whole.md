---
type: decision
status: accepted
tags:
- adr
links:
- 0023-backups-are-encrypted-by-restic-here-and-off-the-server
created: '2026-12-26T00:00:00'
updated: '2026-12-26T00:00:00'
rules:
- id: tetra-mail-restore-never-into-live
  description: Mail from a backup only ever goes into a new folder of a mailbox, through Dovecot's own import. The panel
    never writes into a mailbox's files, and never replaces what is there.
  severity: error
- id: tetra-one-folder-of-a-volume
  description: Mount one folder of a volume with `Mount.folder` and `run_once`, which refuses Docker older than 26. An
    older engine mounts the whole volume and says nothing.
  severity: error
---

# ADR 0027: Mail is backed up whole, and comes back one mailbox at a time

## Context
One Mailcow holds the mail of every team. The panel made no backup of it. Messages are encrypted on the disk with one
key for all, and accounts, aliases and signing keys are in Mailcow's database and Redis, so they only work together.
People ask for one mailbox back, or for an address that was deleted, far more often than for a whole server.

## Decision
The whole mail server is one backup, in a store of its own beside the panel's and the teams' (ADR 0023): the volumes
of mail, keys, Redis, spam filter and queue, a dump of the database, and `mailcow.conf`. Every six hours while mail
runs. Two other ways were left out:

- Mailcow's own script writes all mail to the same disk each time, unencrypted, and it still has to be sent elsewhere.
- A store for each team would let one team's mail be erased alone, but accounts and keys are shared by all, and a lost
  server would have to be put together from many pieces.

restic says nothing of a message that is renamed while it reads a folder. So the panel compares the names on the disk
with those in the backup, tries up to three times, keeps the best, and says how many are missing.

One mailbox comes back by taking its folder out of the backup, beside the live mail, and letting Dovecot import it into a
new folder. Dovecot opens the encrypted messages and keeps dates and marks. Its plugins for quota and sharing are off
in that one command: with the first a mailbox that gets full stops it halfway, and with the second the sharing of
today would become that of the backup. So the panel checks for room itself, and counts what came back.

Each backup records which mailboxes it has and whose they were then. A team never gets mail from before a domain was
theirs.

## Consequences
A customer's mail can't be erased from backups alone: it goes with time, or with whole backups of mail. One folder of a
volume needs Docker 26. Calendars and contacts are in the backup, and only come back with the whole server, which is by
hand until its own step is built.

`tests/test_real_mail.py` runs all of this against a real Mailcow, an older one and the newest, whenever this code
changes (`.github/workflows/mail.yml`).
