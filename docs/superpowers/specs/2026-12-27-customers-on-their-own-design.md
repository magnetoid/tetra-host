# Customers on their own: private code, lasting files, databases that can't be lost

Date: 2026-12-27. Status: approved.

## Why

The audit of 2026-12-27 found four things that stop a customer from running a real app here without the
platform admin's help:

1. They can't deploy a private Git repository. Only the platform's own team can, with the server's token.
2. An app deployed from Git loses every file it wrote (uploads, SQLite) at the next deploy.
3. Copies of managed databases are only on the server's own disk, and nobody is told when one fails.
4. Deleting a database deletes its backups too, at once, without saying which apps use it.

**Goal:** a customer does all four from the console or the CLI, and nothing is lost for good without the panel
saying so first.

**Not in this package:** a GitHub App or signing in with GitHub, deploy on push for hosts other than GitHub,
a size limit on volumes, sharing a volume between apps, volumes for installed or imported apps, copies of Redis.

**It has failed if** one team can read another team's repository or backup, if a private key is seen anywhere
after it is made, or if a deploy or a removal deletes files that the person didn't name.

## How it ships

Four parts, each its own plan and pull request, in this order. None needs another one to be useful; part 4 reads
better once part 3 is in.

---

## Part 1: private repositories

### Approaches

| | What it means | Trade-off |
|---|---|---|
| **A deploy key per repository (chosen)** | The panel makes an SSH key pair; the person pastes the public half at GitHub, GitLab or any Git host | Works everywhere, reads one repository only, no account of anybody involved. One paste per repository |
| An access token | The person makes a token and pastes it | A secret typed by hand, often opens all their repositories, runs out |
| A GitHub App | One click, choose repositories | Best to use, but GitHub only, needs a registered app and a public callback. Can come later beside keys |

The approved plan said a key per *app*. A key per *team and repository* is better: it exists before the first
deploy, two apps from one repository share it (GitHub refuses the same key on two repositories, not two apps on
one), and previews and deploys on push use it without anything of their own.

### What the person does

New app, or a new repository in the app's Git settings:

1. Types the address. If the panel can't read the repository, it says so and offers **Use a private repository**.
2. The panel shows the public key with **Copy**, and where it goes ("In GitHub: Settings, Deploy keys, Add deploy
   key. Leave 'Allow write access' off."), with a link for GitHub and GitLab.
3. **Check access.** When it answers "The panel can read it", the deploy can start.

The Git section of an app shows the key's fingerprint and the day it was made, **Check access**, and **Make a new
key**. A new key takes the old one's place only after a check with it passes, so an app never loses access halfway.

CLI: `tetra deploys key show|make|check|rm REPOSITORY`. AI apps: `check_repository` (reads) and
`make_deploy_key` (a change; returns the public half only).

### How it works

- Table `deploy_keys`: `id`, `tenant_id`, `repository` (host, port and path, written one way), `public_key`,
  `private_key` (encrypted with `app/services/secrets.py`), `host_key`, `state` (`waiting` or `in_use`),
  `made_at`, `checked_at`. At most one of each state per team and repository.
- Ed25519, made with `cryptography`, which the panel already has. No answer, log or audit entry ever holds the
  private half.
- **`https://github.com/a/b` and `git@github.com:a/b.git` are the same repository.** When a key is in use for it,
  the panel clones over SSH whatever way the address was typed. This holds for github.com, gitlab.com and
  bitbucket.org; another host needs its SSH address.
- `Builder` gets the key for one call. It writes it to a file (0600) with a name of its own per deployment, outside
  the folder that is built, passes `GIT_SSH_COMMAND` to that one `git` process, and deletes the file whatever
  happens. Old files are cleared when the panel starts.
- A key is used only for its own team's deploys. The key goes before the server's `GITHUB_TOKEN` when both would do.
- **The host's identity.** The keys of github.com, gitlab.com and bitbucket.org ship with the panel. Another host's
  key is saved at the first check and must stay the same; a changed one stops the deploy and says so.
- **When that identity changes**, the app's Git section shows the old and the new fingerprint, and an owner or manager
  can say **This is the right host**. A new deploy key alone never accepts it.
- **No way into the server's own network.** For SSH addresses the panel looks up the host itself, refuses addresses
  that aren't public (loopback, private, link-local), and connects to exactly the address it checked. This holds for
  the platform's own team too. A Git host that runs here is reached by its public address. The rule goes into one
  helper in `app/services/`. Clones over HTTPS go on as today; package 2 brings them, cron jobs, checks and webhooks
  under the same rule.
- The limit is the same as for other changes: owners and managers make keys; everyone in the team may see the public half.
- When the last app of a repository is removed, its key goes too. A key nobody used within 7 days also goes.
- Clear words for the usual failures: "This repository doesn't know the panel's key", "The Git host isn't the one it
  was", "The key can't be read any more. Make a new one." (when `APP_SECRET` was changed).
- `scripts/install.sh` installs the SSH client, and `scripts/check-production.sh` checks for it.
  `docs/OPERATIONS.md` keeps its rule that the service user has no SSH key of its own.

---

## Part 2: volumes for apps from Git

### What the person sees

In an app's **Volumes**, which only lists today: **Add a volume**, with a name (`uploads`) and the folder in the app
(`/app/uploads`). "Files in this folder stay when you deploy. Everything else starts fresh." The change applies at the
next deploy, and the screen offers **Deploy now**.

**Files that are already in the folder come along.** At that first deploy the panel stops the running version, copies
the folder into the new volume, and only then swaps. (Stops, not pauses: Docker wakes a paused app when it is replaced,
and what it writes then would be lost.) If copying fails, the deploy fails and the running version goes
on, with its files. The same happens when the folder of an empty volume is changed.

The folder can be changed later; the name can't. **Detach** leaves the files and lists the volume as "Not used by the
app", with **Attach again** and **Delete its files** (type the name).

CLI: `tetra apps volumes APP [add NAME PATH | move NAME PATH | detach NAME | delete NAME]`. AI apps may add, not
detach or delete.

### Approaches

The new version is checked beside the old one before it takes over. What does that copy see?

| | Trade-off |
|---|---|
| **Empty volumes of its own (chosen)** | Two versions never write the same files. The check doesn't prove that the new version gets on with the old files |
| The real volumes | A true check, but two programs write one SQLite file at once, and a failed version may already have changed the data |
| No volumes | An app that needs its folder fails the check for no reason |

To cover what the check can't see, an app with volumes is **checked once more after the swap**. If it doesn't answer,
the panel puts the last working version back and says so, with today's variables and volumes, as a rollback does. The
files stay as the new version left them, and the message says that too. With no earlier version, or when its image is
gone, the new one stays up and the deploy is shown as failed.

### How it works

- Table `app_volumes`: `tenant_id`, `project`, `name`, `path`, `attached`. Unique by app and name, and by app and
  path among the attached. At most 10 per app.
- `compose_for_image` takes the volumes and writes them as named volumes, so Docker calls them `<app>_<name>`.
  `DeploysService._stack` is the one place that loads them, so deploys, rollbacks and going on after a restart all
  get them.
- Name: lowercase letters, digits and dashes, at most 30. Path: absolute, no `..`, not `/` nor inside `/proc`, `/sys`,
  `/dev`, `/etc`, `/bin`, `/usr`, `/lib`, and no path inside another volume of the same app.
- **Nobody inherits somebody else's files.** A deploy from Git checks, as installs do today, whether Docker already has
  volumes under the app's name that `app_volumes` doesn't know for this team, and refuses if so. When a first deploy
  fails after its volumes were made, they are recorded as kept data before the app's name is given back.
- **Apps that don't run as root** can't write to a new, empty volume. When the volume is first made and the image has a
  user, the panel gives that user the folder. If it can't tell who that is, the deploy log says so and goes on.
- Previews get empty volumes of their own, deleted with the preview. The page says so.
- Backups need nothing new: a volume of a Git app is already found and copied. A detached one isn't copied any more.
  Its newest copy stays while the app exists and can be restored after **Attach again**. Detach says this.
- Removing the app now offers **Also delete its data** for Git apps too, off by default. Kept volumes are listed under
  the project's kept data, as for installed apps.
- **A bug to fix on the way:** an app removed while it is being deployed loses its volumes
  (`_replace` calls `remove_stack(volumes=True)`). Removal ends the deployment and
  waits for it, so that it always finishes last, records what is left, and no volume stays behind without an owner.
- What a volume takes on the disk is already measured once a day and shown in Usage. There is no limit yet, and the
  screen doesn't promise one.

---

## Part 3: databases in Backups

### Approaches

| | Trade-off |
|---|---|
| **Databases as items of Backups (chosen)** | Same store, encryption, schedule, copies off the server and alerts as apps. A team's copies stay in that team's own store |
| Copy the folder `data/db-backups` off the server | Few lines, but puts every team's data in the panel's store, where a team can't see or restore it, and up to a day late |

### What the person sees

A project's **Backups** lists its databases beside its apps: last copy, here and off the server, restore. The
database's own page says "Copied every night with the project" and links there. Backups made by hand on that page
work as before.

### How it works

- `stacks_in`, `run_due` and `app_of` take managed databases of the environment too. PostgreSQL, MySQL and MariaDB
  need no new column.
- The dump and restore are the ones managed databases use today (`db_engines`: one database; for PostgreSQL the
  restore either happens whole or not at all), not the whole-server dump used for databases inside apps.
- **One nightly copy, not two, and never fewer than somebody chose.** Where Backups is on and set up, it copies every
  database of the project each night, also one whose own schedule is off. The older schedule (`backup_cron`) stops only
  where it was left as the panel set it: once a day. One that a person changed, such as every hour, goes on beside
  Backups with its own number of copies. Where Backups isn't set up, the older schedule goes on for all, so no server
  ends up with none. `tetra db schedule` and the project's setting say what applies.
- Copies left from an older schedule that stopped are removed one by one, each after as many days as copies were kept.
  Today's rule runs only after a new copy, so it would keep them for ever.
- **Told when it fails.** Backups already sends `backup.failed` and `backup.copy_late`. The older schedule sends
  `backup.failed` too, for scheduled copies only. Email follows in package 3 through the same events.
- One restore at a time per database: each of the two ways refuses while the other works on it.
- Redis isn't copied, as today, and Backups says "Redis isn't backed up" instead of leaving it out silently.
- `tetra backup list|now|restore` and the AI apps' reading tools show databases without new commands.

---

## Part 4: deleting a database

### What the person sees

**Delete** opens one dialog, the same on both pages where it can be done today:

> **Delete orders-db?**
> 2 apps use it and will stop working: `shop` (DATABASE_URL), `worker` (DATABASE_URL).
> The panel makes a last backup first and keeps all its backups for 14 days, until 10 January 2027.
> Type `orders-db` to delete it.

When no app is found, it says "No app here refers to it. An app that has its address typed in by hand isn't seen."

**Redis** has no backups, so its dialog says something else: "Redis can't be backed up. Its data is deleted for good."

If the last backup fails, nothing is deleted, and the dialog offers **Delete without a last backup**. That is the way
out for a database that no longer starts.

The project then lists **orders-db, deleted 27 December, backups until 10 January**, with **Bring back** and **Delete
the backups now**. Bring back makes a new database with the same name, engine and version and loads the chosen
backup. The backups stay listed until their date also after that, so a wrong choice can be put right. Apps that refer
to the database by name need one deploy, because the password is new.

### Approaches

| | Trade-off |
|---|---|
| **Delete it, keep the backups, bring back as a new database (chosen)** | Frees memory and disk at once. The password changes when it comes back |
| Only stop it for 14 days | Comes back exactly as it was, but keeps taking the disk and touches every query that lists databases |
| Refuse while an app uses it | Safe, but forces people to edit apps they may be about to delete. The dialog names them instead |

### How it works

- A last dump can take minutes, so deleting is a job: the database shows "Being deleted", and a failure returns it to
  what it was. The job survives a restart of the panel, which either finishes it or gives the database back.
- **Nothing written meanwhile is lost.** The database leaves the team's network before the last dump, so what apps write
  during it fails instead of disappearing. If the dump fails, it is put back on the network.
- Table `deleted_databases`: `id` (the database's own), `tenant_id`, `environment_id`, `name`, `engine`, `version`,
  the name of the database inside the server, `deleted_at`, `kept_until`. The rows and files of its backups stay as they are and now belong to this row. The
  password isn't kept.
- The scheduler clears what has run out, once an hour. 14 days is a setting of the Databases plugin.
- The name is free at once. If it was taken again meanwhile, Bring back asks for another one. The database inside the
  server keeps its old name either way, because a MySQL dump names it.
- Kept backups don't count towards the plan's number of databases. Their project can't be deleted while they are
  there, the same rule as for kept data of apps, with the same way out.
- **The nightly copies in Backups count too.** Those on the server stay until `kept_until` instead of ending at once as
  for a removed app, and Bring back offers them beside the last backup. This matters most when a database no longer
  starts and the last backup can't be made. Those off the server run out by their own date.
- `DELETE /api/v1/databases/{id}` now needs `confirm` with the name and accepts `without_backup=true`. It answers
  409 with the apps that use the database unless `even_if_used=true`. It returns 202 with the job's state.
  `GET /api/v1/databases/{id}/users` lists the apps and variable names, never values.
- An older `tetra` gets a clear 422 that says to update; nothing is deleted by an old client without the name.
- `tetra db rm NAME` shows who uses it and asks for the name; `--yes` alone is no longer enough for a database in
  use (`--even-if-used`). `tetra db deleted`, `tetra db bring-back`.
- AI apps can see who uses a database. They get no tool to delete one; ADR 0012 gets a line that says so.

---

## For all four

- New tables through Alembic. Three open branches add migrations too, so each part takes its number and parent when it is built.
- Every query is by team; each part has tests that a second team can't read, use or guess the first team's keys,
  volumes, copies or deleted databases.
- The console, its sample data, the CLI and the AI tools change together. Words in the interface: "account" and
  "team", plain sentences.
- What only a real Docker or Git host can prove goes into the existing CI job with a real Docker: cloning over SSH from
  a throwaway Git server, a file that outlives a deploy and a rollback, a database deleted and brought back.
- `docs/OPERATIONS.md` and one decision record per part.

## Left to the builder

Names of functions and files, the exact layout of screens within the console's existing parts, texts of errors not
quoted here, how the job's state is stored, and how the user of an image is found out.
