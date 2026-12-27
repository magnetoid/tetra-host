# Backups of mail and databases, off the server and proven

Status: approved by the owner on 26 December 2026. Step 1, mail, is built (`../plans/2026-12-26-mail-backups.md`). Databases, the
weekly proof and the lost server are not.

It continues `2026-12-23-backups-design.md`, whose first step (the panel and the apps, here and off the server) is
built. This is its second and third step, and the mail that it left for a design of its own.

## Why

Three things can still be lost for good:

- **Mail.** The panel makes no backup of it at all. Mail can't be made again from Git or a template.
- **Managed databases.** They are dumped every night, but to the disk that they live on. Deleting a database deletes
  its backups in the same moment.
- **Trust.** Nobody knows that a backup works until it was restored once.

Success is: the disk dies, and mail, databases, apps and the panel come back from the storage, losing at most six
hours of mail and one day of the rest. And: somebody deletes the wrong database or empties a mailbox, and has it back in
minutes.

## What people get

**A project's Mail tab, on a mailbox: Backups.**

```
ana@shop.example                                     Last backup  Today, 12:00

Bring back mail from    [ 20 December, 18:00  v ]
It is put in a new folder, "Restored 20 Dec". Nothing that is there now changes.

                                                                 Bring back
```

**A project's settings, Backups.** Its databases are in the same list as its apps, under the same time and the same
number of days. The separate Database backups section goes away.

**Restoring a database.** Two ways: **into a copy** (a new database beside the present one, to look at first), or
**replace what is there** (what is there is backed up first, as today).

**Deleting a database.** It stops at once, and stays under "Recently deleted" in its project for 7 days. "Bring
back" starts it again with the same address, password and data. "Delete for good" doesn't wait.

**Platform admin, Backups.** A row for the mail server beside the one for the panel, and "Last proven" for everything.
While there is no recovery key or no storage, it says at the top what isn't protected, and each project's Backups says
it too.

## Approaches for mail

| | How | Good | Bad |
|---|---|---|---|
| **A. The whole mail server into the same encrypted store as the rest** (recommended) | restic reads the mail's volumes and a dump of its database, every six hours | Only what is new is stored and sent. One backup holds mail, accounts and keys that belong together. One mailbox can be taken out of it | One store for all teams, so one team's mail can't be erased from it at once |
| B. Mailcow's own script | A full archive each time | Made by Mailcow | The whole mail is written to the same disk each time, not encrypted, and still has to be sent elsewhere |
| C. Each mail domain into its team's store | As A, but split by domain | A team's mail can be erased or handed over alone | Accounts and keys are shared by all, so they need a store of their own, and a lost server is put together from many pieces |

A is recommended. What it lacks is limited by time: mail leaves the storage after 30 days, and 30 more for what the
storage itself protects. Mailboxes that a customer wants erased at once from backups are done by hand by a platform admin.

For databases there is one sensible way: the store that apps already use, as decided on 23 December.

## How it works

### Mail

**One backup holds**, all from the same moment as nearly as possible:

| What | Why |
|---|---|
| The messages (`vmail`) | The mail itself |
| The keys that open them (`crypt`) | Mailcow encrypts messages on the disk. Without these the backup can't be read |
| A dump of its database | Domains, mailboxes, passwords, aliases, calendars and contacts |
| Its Redis, told to save first | The keys that sign outgoing mail (DKIM) |
| What the spam filter learned, and mail waiting to go out | So that it goes on as before |
| `mailcow.conf` and `data/conf` | Its settings |

The volumes are found by the labels that Docker keeps, not by name. The search index and the virus lists aren't copied:
Mailcow makes them again. If Mailcow isn't on this server, the panel says that its mail isn't backed up.

- **When:** every six hours, or once a day. **Kept:** 3 days here and 30 off the server, like the rest.
- **Mail goes on meanwhile.** A message that somebody moves in the moment of copying can be missed, and
  restic doesn't say so. So the panel compares the messages on the disk with those in the backup, and makes another pass
  at once if any are absent, three at most. What is still absent is said on the backup, and is in the next one.
- It is part of the core, like mail itself and like the panel's own backup. Switching the Backups plugin off doesn't
  stop it.
- It waits in the same queue, so it never runs beside another backup, and the rule of 20 GB free holds for it too.
- The store has a key of its own, kept in the panel's database. So the recovery key opens it, through the panel's backup.

**Bringing back a mailbox.** Its files are taken from the backup into a folder of their own beside the live mail, and
Dovecot's own import puts them into a new folder of that mailbox. Then the files are removed. Nothing is overwritten
and nothing is deleted. It is refused when the mailbox has no room left. A mailbox that was deleted is made again first,
with a new password, and then filled.

Owners and admins of the project's team can do this for the mailboxes of its domains, and platform admins for all. It
is written to the activity log, because it brings back mail that its owner may have deleted on purpose. AI apps
can see when the last backup was, and nothing more.

**There is no button to put the whole mail server back.** It would undo everybody's mail of the last hours. It is
part of the page for a lost server.

### Databases

- Managed databases join the queue and stores of the Backups plugin, as items of kind `postgres`, `mysql` or, for Redis,
  files after it was told to save. The environment's plan decides time and days. When an environment
  moves over, it gets the longer of the two numbers of days it has now, up to 7 here.
- **The old nightly dump goes on wherever the new way can't run:** no recovery key yet, or the plugin is off. One
  function answers which of the two backs a database up, so there is never none.
- Dumps made before stay in the list, marked "On this server only". Those made on schedule go as their number of days
  ends, and those made by hand stay until deleted.
- **Recently deleted:** the containers are removed, the volume stays for 7 days, and then it is deleted with the
  backups on this server. The name is free at once. If it was taken meanwhile, "Bring back" asks for another. The
  7 days count towards the team's storage, but not towards the number of databases that it may have. Before a deletion
  the panel names the services that refer to it.
- Deleting a project or a team is refused while it has something recently deleted, as it is for kept data today.

### Proof

Once a week, on Sunday from 04:00 UTC, the newest backup **from the storage** is restored into a place without a network
and removed afterwards. One at a time, with low priority:

- **Database:** it loads without an error, and has as many tables as were noted when it was made.
- **Files:** their number and size match.
- **Mail:** its database loads, and messages from three mailboxes open with the keys from the same backup. Other
  mailboxes each week.

What needs more than the free space above the 20 GB is not tried, and says "Too large to prove here". A failed proof is
shown to the project and to platform admins, and goes to the team's webhooks as `backup.not_proven`.

### A lost server

`docs/LOST-SERVER.md` and one script bring everything back on an empty server, from the recovery key and the storage's
address and key: the panel, then mail, then each team's databases and apps. Before this counts as finished, it is done
once on a rented machine, with real backups, and the time it took is written down. That machine is then deleted. Mail isn't sent
or received by it: it gets no address, and outgoing mail is blocked.

### The same in the CLI

`tetra backup list|now|restore` know databases and mail, `tetra backup restore --into NAME` makes a copy, `tetra mail
restore ADDRESS --from ID`, `tetra db deleted|bring-back`. `tetra db backup|backups|restore|schedule` stay and lead to
the new way.

## Order of building

Each step is useful alone, and each is released apart.

1. **Mail**, both places, and bringing back a mailbox. It is first because it is the largest thing without any backup.
   The first piece of work is a trial on a test mailbox in a throwaway Mailcow: that the import opens
   encrypted messages, and that a running mail server is copied whole.
2. **Databases**, restoring into a copy, and Recently deleted.
3. **Weekly proof.**
4. **The lost server**, with the rehearsal.

## Not included

- Mailboxes and sites that are still in Plesk. They come with the move from Plesk.
- Undoing the removal of an app. Its volumes can already be kept, and its backups off the server stay 30 days.
- Going back to any minute, a second server that takes over by itself, and storage that a team brings.
- A public status page kept off the server. It is worth having, and small, but it is no backup.
- Charging for backup space.

## What the owner does

1. **Now, before anything is built:** write down the recovery key and connect a private bucket, in Platform admin,
   Backups. From that night on, the apps and the panel are backed up, with what is live today.
2. Approve this design.
3. Before the trial on live mail, choose a test mailbox. Before the rehearsal, agree to renting a machine for a day.

## Risks

- **A first backup of the mail needs its whole size** on this server, or goes straight to the storage when that would leave
  less than 20 GB free.
- **Not proven yet:** Dovecot's import with encrypted messages, and copying the mail while it runs. That is why both are
  the first piece of work. If the import fails, a mailbox is brought back over IMAP instead.
- **Six hours of mail** can be lost with the disk. Less needs a second mail server.
- **Everybody's mail is in one store.** It is encrypted before it leaves, and only the panel has its key, as with the live mail.
- A database deleted by mistake holds its space for 7 more days.

## Left to the build plan

Names of tables and endpoints, how the version of Mailcow is noted with a backup, and how the messages for the proof are opened without a mail server.
