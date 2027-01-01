# Operations

## Health endpoints

- `/health` confirms the app booted and the plugin registry loaded.
- `/ready` exposes whether provider credentials are configured.

## Provider checks

- Tetra Engine: confirm `docker compose ls` works for the service user, then that `tetra deploys list` shows deployments.
- Coolify importer (optional, only while apps are being moved off Coolify): set `COOLIFY_URL`, `COOLIFY_TOKEN` and `COOLIFY_DATA_DIR`, then `tetra import coolify <app_uuid>` returns a plan.
- Mailcow: verify `MAILCOW_URL` and `MAILCOW_API_KEY`, then confirm the `/mail` page lists domains and mailboxes.
- Cloudflare: verify `CLOUDFLARE_API_TOKEN`, then confirm the `/dns` page lists zones and records.

## Admin access

- Bootstrap admin credentials come from `ADMIN_BOOTSTRAP_*` during initial creation. Later starts
  make no admin from them while there is a platform admin who can sign in.
- To create the first admin or recover an environment, run `scripts/bootstrap-admin.sh`.
- Rotate passwords by updating the local admin record through the application code path before production handoff.
- A new password signs the person out everywhere else: sign-ins carry a mark of the password
  (`app/services/password_mark.py`). API keys and AI apps go on until somebody ends them.

### Wrong passwords and codes

Only failures count, on every way in: signing in (console, old panel, API, CLI) and entering your password to change it, to change your email or to turn off the second step.

| | How many | In |
|---|---|---|
| From one address (IPv6: one /64 network) | 5 (`LOGIN_RATE_LIMIT_ATTEMPTS`, 0 for no limit) | 5 minutes (`LOGIN_RATE_LIMIT_WINDOW_SECONDS`) |
| For one account, from all addresses | 30 | 15 minutes |
| Codes for one account, after a right password | 10 | 15 minutes |

Beyond that the answer is 429 with `Retry-After`, also for the right password. Sessions that are open keep working. Invites have only the limit per address. The counts are in memory: restarting the panel clears them.

The address comes from `X-Forwarded-For`, which nginx sets and the console passes on. If something else stands in front of nginx, such as a CDN, nginx has to be told to take the person's address from it (`set_real_ip_from`), or everybody behind it shares one limit. The same is true for a few minutes while the first version with these limits is rolled out, until the console is switched too, and after `--rollback-console` to an older one.

A code from an authenticator app works once.

## Accounts

An account is one customer's: its people, projects, domains and mail. Its people are called a team, and "tenant" is only a word of the code. Platform admins see every account under Platform admin, Accounts (`/admin/accounts`), or with `tetra accounts list` and `tetra accounts show SLUG`.

- **A new one**: New account, or `tetra accounts new NAME --owner EMAIL [--plan KEY]`. It answers with a link for its owner, who chooses their own name and password. The panel doesn't send it: you do. Without a plan it gets the one new accounts start on.
- **The link** works once, for 14 days, and is shown only then: the panel keeps just its hash. When it is lost, make a new one on the account's page or with `tetra accounts owner-link SLUG EMAIL`; the one before stops working. A link that went to a wrong address is ended with Cancel the link, or `tetra accounts cancel-link SLUG EMAIL`. The CLI prints the link without the console's address, which it doesn't know.
- **An owner who can't get in**: make somebody else in the account an owner on its page, or send a link to another email with `owner-link`. An email that belongs to somebody in any account, also somebody who was removed, can't be used for a link.
- **Owners** make other owners themselves under Settings, Members, or with `tetra team role ID owner`. An account always keeps at least one.

What a platform admin does to an account is recorded in the platform's audit log and in that account's own Activity. The page asks the mail server for the number of mailboxes for 5 seconds at most, and says "Unknown" when it doesn't answer.

## The audit log

Every change leaves an event, whether it was made in the console, with `tetra`, through an AI app or on the old pages. An event says who, what, when and, for an AI app, through which one. Reading leaves none, and neither do a refused change, a trial message or the place of a card on a map. No event holds a password, a key or the value of a variable.

- **Where to read it**: an account's people see their own events under Activity, and a project's page shows those about the project. Platform admins see everybody's in Platform admin, Audit log, or with `tetra audit [--account ACME] [--actor EMAIL] [--action deploy.]`; `--csv` and Download as CSV make a file.
- **Sign-ins** (`auth.sign_in`, `auth.sign_out`, `auth.sign_in_blocked`, and changed passwords) are seen by owners and admins, and by the person themself. They say from which network address, and that part is deleted after 90 days.
- **A new way to change something** goes into `LEAVES` or `LEAVES_NONE` in `tests/test_audit_complete.py`, and its event gets a sentence in `apps/console/src/plugins/core/activity-words.ts`. The tests fail until both are done.

## Database migrations (Alembic)

Schema changes are versioned with Alembic (`alembic.ini` + `alembic/`). The
adoption model is deliberate, because the platform has a live database:

- **On PostgreSQL only `alembic upgrade head` makes and changes tables.** An empty database gets the tables as they
  were at `0033_variables_seen` (`app/db/tables_at_0033.py`, never edited) and then every later migration. The panel
  itself makes no table: on a database that is empty or behind it doesn't start, and says which command to run.
  One that is newer than the code starts with a warning, so that going back to the version before works.
- **A new SQLite database** gets its tables from the models at the first start and is stamped at the newest
  migration. One from before Alembic is brought up to date and stamped (`app/db/old_sqlite.py`).
- **Every schema change** gets a migration of its own. Don't add columns to `old_sqlite.py`.
- The rows that every start makes sure of (plans, the platform's team, a platform admin) are in
  `app/db/first_rows.py`, for both databases.

Day-to-day:

```bash
# Author a migration after changing a model in app/models/
.venv/bin/alembic revision --autogenerate -m "add widget table"
# review the generated file in alembic/versions/, then:
.venv/bin/alembic upgrade head          # apply
.venv/bin/alembic current               # show the applied revision
.venv/bin/alembic downgrade -1          # roll back one (if downgrade() is written)
```

`.venv/bin/alembic check` compares the models with a PostgreSQL database that is up to date. The tests do it too.

The database URL comes from the app `Settings` (same `DATABASE_URL` as the
running app) — `env.py` reads it, so no URL is hard-coded in `alembic.ini`.

**Deploy order matters:** always run `alembic upgrade head` *before* restarting
the service so the schema is at head when the app boots. Use the deploy script,
which does every step in order and stops at the first failure:

```bash
sudo /opt/tetra-host/scripts/deploy.sh                    # backend + console from origin/main
sudo /opt/tetra-host/scripts/deploy.sh --backend-only
sudo /opt/tetra-host/scripts/deploy.sh --rollback-console # back to the previous console build
```

- **Backend:**
  - backs up the SQLite database to `data/backups/` (keeps the last 10);
  - pulls `origin/main`, installs requirements, runs `alembic upgrade head` and
    `check-production.sh`;
  - restarts `tetra-host` and waits for `/ready`.
  - If it isn't ready, it prints the commit and backup to go back to.
- **Console:** `tetra-console` (`apps/console`, port 8099).
  - It builds into its idle slot (`.next-a` or `.next-b`) while the current build keeps serving, and
    is switched only after a successful build. If the new build doesn't answer, the old one comes
    back. The active slot is recorded in `data/console.env`.
  - Old addresses such as `/mail` lead to their new place. `/api/health` is the console's own.
  - The dashboard from before it (`tetra-classic`, `apps/web`, at `/classic`) is gone (ADR 0033).
    The first console deploy without it, once the new build answers, removes its service, its
    settings and what it had built. Run that deploy in two steps, because the script that is on the
    server still tries to build it: `deploy.sh --backend-only`, then at once `deploy.sh --console-only`.
- **Node:** the console needs Node 22. If the system `node` is older, put a Node 22
  install (with `pnpm`) in `/opt/tetra-host/.node`. Both the script and
  `tetra-console.service` look there first.

## Manual migrations

To run migrations by hand:

```bash
cd /opt/tetra-host && set -a && source ./.env && set +a
sudo -u tetrahost .venv/bin/alembic upgrade head
systemctl restart tetra-host
```

## Managed databases

- Each database is a compose stack named `tdb-<id>` with one `db` service and a data volume.
  It has no published port. It sits on the tenant's network `tetra-t-<tenant>` under its own
  name; a tenant's git-deployed apps join that network on their next deploy once the tenant
  has a database.
- Backups are gzipped SQL dumps in `DATABASE_BACKUP_DIR` (default `data/db-backups`, inside
  the service's writable `data/`), one folder per tenant and database. The scheduler starts
  them at each database's `backup_cron` (UTC, daily 03:00 by default) and keeps the newest
  `backup_keep` scheduled ones. Manual backups stay until deleted.
- A template or database that is being installed is recorded before Docker is done (`unfinished_installs`,
  migration `0026_unfinished_installs`). When it doesn't start, or the panel is killed meanwhile, it is taken back
  with its volumes. That is tried every minute until Docker has done it, and nobody can use it or get its name
  before. One that was cut off more than a day before the panel starts again is kept, and shows in its project like
  any other.
- Errors: since 26 December 2026 each app has a GlitchTip project of its own, named after the app and its team.
  An app that sent crashes before needs the new address from its Errors card. Older projects stay in GlitchTip.
- A restore first makes a backup of what is there (`before_restore`, kept until deleted) and changes nothing
  when that fails. With Postgres the restore is one transaction: it works or the database stays as it was. MySQL
  and MariaDB can't do that, so after a failed restore put the backup from before it back.
- Backups live on the same disk as the databases. Copy `data/db-backups` off the host
  (rsync, restic or a bucket): the Backups plugin below covers apps and the panel, not managed
  databases yet.
- A backup or restore interrupted by a restart is marked failed on the next start.
- Non-platform tenants may create `MAX_DATABASES_PER_TENANT` databases (default 3).
- In the new console a database is a service of a project: "+ New service", Database adds one to an
  environment, and its row on Overview opens its own page (connection details on request,
  backups, restore, removal). The schedule is set once per environment, in the project's
  settings under Database backups; it writes the same `backup_cron` and `backup_keep` on each database
  (`tetra db schedule <project>/<env> --time HH:MM --days N`).
- Databases made before projects sit in the shared "Databases" project. Sort them with Move a
  service in a project's General settings (`tetra project move`); a move is refused, with the
  variables named, while a `${{service.field}}` reference ties the service to its environment.
- **Marketplace.** Ready-made apps are on the page Marketplace (plugin `templates`), where "+ New service" leads too.
  `app/catalog/templates.json` is what comes from the source, `app/catalog/shelf.json` what we decide: names, the
  fourteen categories, which templates are one app (its first kind is recommended), which are popular, and under
  `not_yet` those that pass the safety check but can't start here, each with its reason. A new template has to be put
  into one of the two, or `tests/test_shelf.py` fails. `tetra apps search` and `tetra apps show` tell the same.
- Removing an app from the marketplace keeps its
  volumes unless "Also delete its data" is ticked (`tetra project rm-service --data`).
- **Kept data.** Docker gives a volume to whatever is next started under the same name. So a removed app
  whose volumes are still there keeps its name: nobody can take it, on any way an app is made (table
  `kept_data`, `app/services/kept_data.py`). The project's Overview lists it, and owners and admins delete the
  data there (`tetra project delete-data SLUG NAME --yes`). Its backups on this server go too. A project or
  environment can't be deleted before that. When Docker can't say what is left, the name stays taken.
  Volumes of apps removed before migration `0022_kept_data` are in no list. A template or an import isn't put
  where such volumes are, and the panel's log names them. Docker joins the app and the volume with "_", so the
  volume in the way can be of an app with a shorter name: `wiki` with `db_data` and `wiki_db` with `data` are the
  same volume. Look at one with `docker volume inspect <name>`, and remove it by hand only when you know whose it
  was: `docker volume ls --filter label=com.docker.compose.project=<app>`.
- **When a name is refused.** An app's name is one for the whole server: it names the app's containers, its volumes
  and its address. A new app from Git, a template, a preview or an import gets "The name 'x' is taken" when
  - an app, a preview or a database of any team has it, also one whose first deployment failed but which is still in
    its project,
  - data of a removed app is kept under it (above),
  - an import from Coolify uses it at the moment: `x` during the switch and the way back, `x-staging` from the start of
    the trial until the switch is done,
  - Docker has containers or volumes under it that the panel has no record of, such as a stack somebody started by
    hand. The panel's log then says how many. `docker ps --all --filter label=com.docker.compose.project=x` and
    `docker volume ls --filter label=com.docker.compose.project=x` show them. Remove them only when you know whose they
    are. A platform admin can also give the stack to its account, so that the panel has it
    (`POST /api/v1/tenant-resources`).

  An import marks its containers and volumes with the label `com.cloud-industry.tetra.import=<run>`. It replaces,
  stops or removes only what runs of the same app made, and nothing of a run that is over (finalized or ended).
  It is refused for `x` also when there is an `x-staging`, such as a trial copy that couldn't be removed, which the
  import's log says. Its volumes have no label of Compose:
  `docker volume ls --filter label=com.cloud-industry.tetra.import` shows them. What an import left before there were
  marks counts as somebody else's: clear it by hand first. An app that was live then can still go back.

  When Docker doesn't answer, the panel says so and starts nothing. An import asks at the plan, and again before the
  trial and before the switch: a plan holds no name. A name is free again only once Docker has removed what was under
  it, so an app that can't be removed stays in its project. Names that begin with `tetra-fill-`,
  `tetra-size-`, `tetra-import-` or `tetra-backup-`, or have `_next-` in them, are the panel's own.
- **An image's labels.** Containers get the labels of their image, and the router and the panel know a container by its
  labels. A version whose image has one that begins with `tetra` or `com.docker.compose.` isn't started. Take the
  `LABEL` line out of the Dockerfile, or use another base image.
- **An imported app that is removed** ends its import (`ended` in `tetra import list`). Coolify's containers stay
  stopped, and can be started in Coolify. Its port isn't given to another import, because nginx may still lead the
  old address there: take that line out. Going back stops only what the import started itself, and can be tried again
  when it failed.
- The old addresses `/databases`, `/apps`, `/dashboard`, `/deploys` and `/logs` lead
  into the console; `/databases/<id>` finds the database's page through
  `/go/database/<id>`. An app's own pages (`/apps/<name>/…`) go through
  `/go/app/<name>` to its project.

## Backups

The Backups plugin (`app/modules/backups/`) copies each app's files and the databases inside it every
night, first to this server and then to a storage off it. The panel itself is copied at 02:30 UTC, also
while the plugin is off. restic does the work, in a container of its own (`restic/restic`), so nothing is
installed on the server. Everything is encrypted before it is written.

**Set it up once, as a platform admin** (Platform admin, Backups; `tetra backup status` shows how it stands):

1. **The recovery key.** It opens the panel's own backup, which holds the keys of all the others. It is
   shown once and must be typed again before any backup is made. Keep it outside the server, such as in a
   password manager. **If the server and the key are both lost, nobody can open the backups.**
2. **The storage**, a bucket at Backblaze B2. Pick the region when you open the account: it can't be changed
   later. Make the bucket private, and let it keep old versions for 30 days or for good. Make an application
   key for that bucket alone, without the right to delete files. Their command line lets
   you name each right:

   ```bash
   b2 key create --bucket YOUR-BUCKET tetra-backups listBuckets,listFiles,readFiles,writeFiles
   ```

   Type the bucket, the key's ID and the key into the panel. It asks Backblaze what the key may do, now and
   once a day, and says "Protected for 30 days" only when somebody who takes over this server couldn't
   destroy the backups. Without a storage, backups are only on this server.

**How it works from then on**

- The time and the days are set for each environment, in the project's settings under Backups
  (`tetra backup schedule <project>/<env>`): at first 03:00 UTC, 3 days here and 30 days off the server.
- A known database (Postgres, MySQL, MariaDB) in an app is dumped by its own tool while it runs. Other
  volumes are copied as files. "Copied as files, may not restore" means that the files look like those of a
  database the panel doesn't know. An app can be paused while its files are copied.
- Backups leave `BACKUP_KEEP_FREE_GB` (20) of the disk free, and restores 5 GB. A backup that doesn't fit goes straight to the
  storage, and the panel says so.
- A copy that failed is tried again every hour. A failed backup, and a copy that is a day late, go to the
  team's webhooks as `backup.failed` and `backup.copy_late`, once a day for each thing.
- **A restore** (`tetra backup restore <project> <id> --app <name>`) backs up the present state first and
  puts that back if anything goes wrong. The app is offline meanwhile, and a deployment waits until it is
  done. An interrupted restore goes back when the panel starts again. If it
  can't yet, that is tried each minute for an hour, and no other backup starts meanwhile. A database that doesn't start at all
  can't be backed up first, so it can't be restored from the panel. AI apps can look and start a backup, but not restore.
- Backups made by hand stay off the server for 30 days at least. The storage can't be
  changed to another bucket while a backup is made, copied or restored. Changing the storage to another bucket
  leaves those behind that are only in the old one; the panel asks first.
- Removing an app with "Also delete its data" also removes its backups on this server. Those off it stay
  until their date. To erase one at once: `DELETE /api/v1/admin/backups/{id}`. The storage still
  holds what was deleted for up to 30 days.

**Mail.** When Mailcow runs on this server, all of it is backed up every 6 hours, at 00, 06, 12 and 18 UTC, or
once a day at 00 (Platform admin, Backups; `tetra backup mail [--now] [--every 6|24]`). It works like the panel's
own backup, also while the plugin is off: one store for the whole mail server, 3 days here and 30 days off it.

- It holds every mailbox, the key that opens them, Mailcow's database (accounts, aliases, passwords), its Redis
  (among others the DKIM keys) and `mailcow.conf`. Mail keeps coming in and going out meanwhile. A message that is
  moved in that moment can be missing; the panel counts them, says so, and has them in the next backup.
- **Bringing a mailbox back**: its Mail tab, Change, Backups (`tetra mail backups ADDRESS`, then
  `tetra mail restore ADDRESS --from ID`), for owners and admins of the team. Its mail goes into a new folder,
  "Restored 20 Dec", with its dates and marks. Nothing that is in the mailbox changes. It must have room for it, and
  be switched on (Change, Switch on). Calendars and contacts are in the backup, but only come back with the whole server.
- **A deleted mailbox** is under "Deleted mailboxes" for as long as a backup has it
  (`tetra mail backups --deleted DOMAIN`). Bringing it back makes it again, with a new password that is shown once.
  It gets the size that it had, more when its mail needs that, and less when the plan has less left.
- A team sees only backups from the time when the domain was theirs. The platform's own team sees them all, except
  those from when a mailbox was another team's than now: bringing those back would give one team another's mail.
- When a backup of mail or of the panel fails, or its copy off the server is a day late, the webhooks of the
  platform's own team hear of it (`backup.failed`, `backup.copy_late`, with `kind` `mail` or `panel`). So do they when
  Mailcow is still gone an hour after a backup was due. That isn't a watch on the mail server: it may be hours later.
- When one team has a domain and another has a mailbox in it, that mailbox's backups are those of the domain's team.
- A mailbox that went from one team to another while it was copied can't be brought back from that backup by anybody.
- **A Mailcow on another server**, such as one made with `scripts/install-mailcow.sh`, isn't backed up by the panel.
  Platform admin, Backups and `tetra backup mail` say so. Use Mailcow's own
  `helper-scripts/backup_and_restore.sh` there, and keep its copies off that server.
- AI apps see when mail was backed up, and can't bring any back.
- **Bringing a mailbox back needs Docker 26 or newer**, both the command and the engine. An older one can't open one
  folder of the mail alone, and opens all of it without a word, so the panel refuses. Backups work with an older one.
- If a restore is interrupted, the files that it put into `/var/vmail/_restored` are removed when the panel starts
  again, or at the next backup of mail.
- What a backup leaves in a store when the panel is stopped in the middle goes with the next backup of mail. The panel
  only looks for what this server began (`.mail-begun` in the folder of the backups): anything else that its database
  doesn't know is left alone, as after a lost server it may be the newest mail there is.
- **Erasing a customer's mail from backups** can't be done for one mailbox alone. It leaves this server after 3 days
  and the storage after 30, plus the 30 for which the storage keeps what was deleted. To be rid of it sooner, delete the
  backups of mail that have it (`DELETE /api/v1/admin/backups/{id}`), which deletes everybody's mail in them. Every
  backup from the time when the mailbox was there has it. All of them are in `GET /api/v1/admin/backups`, under `mail`,
  with their ids and times. If the storage doesn't answer, its copy goes with the next backup of mail.
- Putting back the whole mail server is done by hand so far.

**Not backed up:** managed databases (they have their own backups, see above), previews, folders of the server
that an app uses from outside its stack, and images. No backup is restored by itself to prove that it
works yet: try one now and then. Bringing back a whole lost server is done by hand so far.

**Opening the panel's backup by hand**, on any machine with Docker. Leave the variables without a value: then
Docker takes them from your shell, and they aren't in the list of programs that run.

```bash
export RESTIC_REPOSITORY=s3:https://s3.REGION.backblazeb2.com/YOUR-BUCKET/panel
read -rs RESTIC_PASSWORD && export RESTIC_PASSWORD            # the recovery key, with its dashes
read -r AWS_ACCESS_KEY_ID && export AWS_ACCESS_KEY_ID         # the key's ID
read -rs AWS_SECRET_ACCESS_KEY && export AWS_SECRET_ACCESS_KEY
mkdir panel && docker run --rm -e RESTIC_REPOSITORY -e RESTIC_PASSWORD -e AWS_ACCESS_KEY_ID \
  -e AWS_SECRET_ACCESS_KEY -v "$PWD/panel:/target" restic/restic:0.20.0 restore latest:/source --target /target
```

It holds `tetra_host.db`, `.env`, the consoles' settings and `stacks/`. With that database and `.env` in place,
a panel can read every team's key and restore from the storage again. On this server the stores are in
`BACKUP_DIR` (`data/backup-store`), one folder for each team and `panel`.

Migration `0021_backups` adds the tables.

## Deployments

- A new version first runs beside the old one, as the stack `<app>_next-<id>`, without visitors. It replaces
  the old one only when it answers: the page set under Health check with a status from 200 to 399, or,
  without a page, an open connection on the app's port. Otherwise the old version stays, and the
  deployment fails with the reason in its log.
- An app that listens on no port, such as a pure worker, fails this check. Deploy such an app as
  part of one that answers, or don't move it to this version yet.
- Variables reach the running app only. Those marked for the build (`tetra deploys env set APP KEY VALUE
  --build-time`) are given to the build too: `--build-arg` for a Dockerfile, which has to name them with
  `ARG`, `--env` for Nixpacks. They stay readable in the image, so secret variables and those with a
  `${{service.field}}` reference are left out, which the deployment's log says.
- **A changed variable waits for a deployment.** Start and Restart use the container that is there, which keeps the
  variables it was made with. "Apply changes" on the Variables tab, or `tetra deploys redeploy APP --commit COMMIT`,
  builds the commit that is live again, so no newer code comes along. `tetra deploys env list` says whether changes wait.
- Whether they do is known from `deployments.variables_seen` (migration `0033_variables_seen`): two hashes made with
  `APP_SECRET`, of what the app got and of what its build got. A version from before that migration, or from before
  `APP_SECRET` changed, has none that can be compared. The panel then says that it doesn't know.
- A variable that can't be read or filled in stops a deployment before it builds, and the log names it. Enter it again.
- When a new version of an app with volumes fails after it took over, the old one comes back with the variables it had,
  read from its own container. If the panel was stopped just then and that container is gone, it gets the ones that are
  saved now, and the log says so.
- For a moment both versions run, so a server needs memory for one more app than it hosts.
- Changes of the database schema must work with the version before, which keeps running meanwhile.
- Stopping the panel doesn't wait for a deployment. At the next start, one that was already replacing
  the old version is finished, because its version passed the check. Every other one is marked
  failed, the old version still runs, and the `_next-` stack is removed. This needs `KillMode=mixed`
  from `systemd/tetra-host.service`; copy that unit to servers installed before, then run
  `systemctl daemon-reload`.
- Removing an app also deletes its variables, push hooks and build settings, so that a new app of the
  same name starts clean. Its domains go too. For its volumes, see Kept data.
- Migration `0010_deployment_details` adds the columns and `app_settings`.

### The GitHub token

- `GITHUB_TOKEN` lets the panel read private repositories on github.com. Only apps of the platform's own
  team (`is_platform_scope`) are deployed with it, because whoever can deploy a repository can read it. It
  counts whose app it is, not who starts the deployment.
- Every other team deploys public repositories, and private ones with a deploy key of its own (below).
  Without a key, a private one fails with "This repository is private, or its address is wrong."
- Give the token read access to the contents of only the repositories that the panel deploys.
- The token isn't written into the cloned folder, so it isn't in an app's image. After updating from a
  version of 2026-12-16 or older, replace the token on GitHub and in `.env`, restart `tetra-host`, and
  deploy the apps built from GitHub once more.
- Programs that the panel starts (git, nixpacks, docker) get none of the panel's settings, and Compose
  doesn't read its `.env`. A template that asks for a name such as `ANTHROPIC_API_KEY` no longer gets the
  panel's key: give the app its own.
- An app without a Dockerfile can't contain links to files outside its repository.
- Don't give the service user an SSH key, a `.netrc` or a git credential helper for private
  repositories: git would use those for every team.
- To find apps of other teams that may have needed the token, and will fail at their next deployment if
  their repository is private:

  ```bash
  sqlite3 -readonly data/tetra_host.db "select distinct t.slug, d.project, d.git_url from deployments d
    left join tenants t on t.id = d.tenant_id
    where coalesce(t.is_platform_scope, 0) = 0 and d.git_url like 'https://github.com/%'"
  ```

### Private repositories

A team reads a private repository with a deploy key: the panel makes a pair of keys for that team and that
repository, a person pastes the public half at the Git host, and a check puts the key in use. In the console it
is in New, App from Git and in an app's settings, Git; in a terminal `tetra deploys key make|check|show|rm`.

- The server needs the `ssh` program (`openssh-client`). `scripts/check-production.sh` warns when it is missing, and a
  deploy or a check then says "ssh isn't installed on it".
- The private half is in the table `deploy_keys`, encrypted with `APP_SECRET`. After `APP_SECRET` changes, deploys
  fail with "The key can't be read any more. Make a new one."
- For one call of git the key is a file in a folder of its own (`tetra-git-key-*` in the temporary folder), which goes
  when git ends. What a killed panel left there goes at its next start.
- A key counts for one team and one repository, and goes before `GITHUB_TOKEN`. It goes with the last app that is
  deployed from the repository, or after 7 days if no app uses it. Its public half stays at the Git host until
  somebody removes it there.
- The panel reads code only from addresses on the internet, never from its own network, whichever team asks and also
  without a key. A Git server that is reachable only inside can't be used. For https this needs git 2.37 or newer: an
  older one looks the name up again by itself after the panel has checked it. So does a proxy, if `HTTPS_PROXY` or
  `HTTP_PROXY` is set for the panel: it has to refuse private addresses itself.
- When a Git host sends an address on, to a repository's new name for example, git doesn't follow. The panel checks that
  place like one that somebody typed, and reads from there.
- On a Git server of a team's own, the user in the address counts too: `alice@` and `bob@` have a key each, and so have
  `git@git.example.com:acme/shop` and `ssh://git@git.example.com/acme/shop`.
- github.com, gitlab.com and bitbucket.org must show the identity in `app/services/git_host_keys.py`. If one of them
  changes it, every deploy from there stops with "The Git host isn't the one it was" until the panel is updated. Compare
  a new one with what the host publishes before you change that file.
- Any other host's identity is kept at the team's first check there. When it changes, deploys stop, Check access in the
  app's Git settings shows both fingerprints, and an owner or admin of the team says whether the new one is right.
  Removing the team's last key for that host forgets its identity.

### Volumes of apps from Git

An app from Git keeps nothing that it writes, unless one of its folders is a volume. Its team says which: in the
console under the app's settings, Volumes, or with `tetra apps volumes APP add uploads /app/uploads`. The rows are in
the table `app_volumes`; Docker calls the volume `<app>_<name>`. Installed and imported apps bring volumes of their
own, which the panel only lists.

- A change applies at the next deploy or rollback. A rollback starts the earlier version with today's volumes.
- The first deploy with a new volume copies what the app has in that folder now, with owners and rights. The app is
  stopped from then until the new version runs: it could go on writing past the copy otherwise. How long depends
  on the files.
- The files are on the disk twice until the new version runs. The deploy refuses to start copying, and stops while it
  does, when less than 2 GB would stay free on Docker's disk.
- A volume that some version has had is never cleared, and gets no files again. Those that are in the folder by then
  stay behind in the old container, and the log says so. Only a copy that was cut off is made again, over what is
  there (`app_volumes.copying`).
- If the deploy fails after the app was stopped, the panel starts it again. "The app couldn't be started again" in the
  log means that Docker refused twice: press Start.
- A folder that only the image has comes from the image. The volume belongs to the user that the image runs as.
- The new version is tried beside the old one with empty volumes of its own. After the swap it gets the real ones and
  is checked again. If it doesn't answer then, the last version that worked is put back. What the failed one has
  changed in the files stays changed: only a backup brings them back.
- Detaching leaves the files on the server, but they are no longer backed up. A detached volume can be attached
  again, also at another folder, or deleted with its files once no running version has it.
- A preview gets the same volumes, empty, and they go with it.
- Removing an app keeps its volumes unless "Also delete its data" is ticked. See Kept data.
- Containers named `tetra-fill-…` do the copying. One that a killed panel left goes at its next start.
- "The server already has other data under the name of the volume 'uploads'" (or "of this app") means that Docker has a
  volume of that name with another label, or one that the panel doesn't know. Look with `docker volume inspect` before
  you delete or rename anything.

## How an app is

One place decides it for the console, `tetra` and AI apps: `app/modules/console/state.py`. It takes what
`docker compose ls` says, the newest deployment, and whether a backup or a restore is at work.

- **"Keeps crashing"**: nothing of the app runs, and Docker starts it again and again. Look at its log.
- **"setup stopped with an error"**: the app runs, but one of its parts ended with an error. A part that ended without
  one is finished and counts for nothing. The parts are asked for with one `docker ps` for the whole server, and only
  when an app has some that run and some that don't.
- **"Stands still since its backup"**: its containers are paused and no backup is at work. Press Restart.
- **"Build failed 29 Dec, 14:05"** stays until a later deployment or rollback succeeds, also when the app is stopped.
- **"Can't be checked now"**: Docker didn't answer in time. The page opens anyway.
- Start, Stop and Restart answer 409 from the moment a deployment waits until it has ended, while the app is restored,
  and while a backup that pauses it reads its files. A version that takes over, a backup and a restore wait for a
  button that is still at work (`app/services/app_turns.py`).
- **A name stays with its team** as long as the app is in a project, also when its first deployment failed. Until an app
  was live, what Docker has under its name isn't the app's: no state, volumes, logs or backups of it are shown.

## A project's map

Overview, once "Map" is chosen, shows the services of a project as cards (`app/modules/console/map.py`). Everything on it is read when the page
is, from the database and Docker:

- A red card is a service with a problem, in the words of "How an app is" above.
- The strips under a card are the volumes that its containers have mounted.
- An arrow means that an app's variables hold a `${{service.field}}` reference to the other service. A database address
  that was typed in by hand draws none.

Where people put the cards is in `map_places`, for each environment and up to 500 of them. Removing a service, an
environment or a project removes its places, and "Tidy up" those of one environment. Losing the table loses nothing else:
the map arranges itself.

## The router and own domains

- Visitors reach apps through one container, the router (`EDGE_CONTAINER`, default `tetra-caddy`), which
  reads its routes from container labels with the prefix `tetra`. `scripts/install-edge.sh` sets it up.
  Give it the values of `EDGE_NETWORK`, `EDGE_CONTAINER` and `EDGE_LISTEN` if they differ from the defaults.
- After a restart of Docker the router can stay stopped, or remember a network that is gone. Apps run on
  but nobody can open them. Run `scripts/install-edge.sh` again: it creates the network, connects the
  router and the apps, and starts the router and the apps that failed because of the network. Apps
  that somebody stopped stay stopped. It names each container it connected and fails if one couldn't be.
  Running it when nothing is wrong changes nothing.
- Each app has a network of its own, `<app>_default`, and the router joins it. So an app can't reach
  one of another team past the router. Apps deployed before that stay on the shared `EDGE_NETWORK`, where
  they reach each other, until their next deployment; one from a template until it is installed anew. The
  panel connects the router again each time it starts.
- Apps come back by themselves when the server restarts, those from templates too. Templates installed
  before 2026-12-23 had no rule for it. The panel gives it to those that run each time it starts, without
  stopping them, and names them in its log.
- A template may only ask for what stays inside its app. One that wants the Docker socket, full access, a
  folder or the network of the server is not in the list, and installing it is refused with the reason
  (`app/services/compose_guard.py`). Folders written as `./data` become volumes of the app. A variable
  may stand only where it changes nothing about what the app reaches (image, environment, commands, health
  check, ports, limits), and `volumes_from` and `network_mode` name only services of the same file. Apps
  installed before are not touched.
- The panel creates a missing network at the next deployment, but never starts the router. A deployment's
  log, the console's Domains page, `tetra domains list` and `scripts/check-production.sh` say when
  it doesn't run.
- An app's own domains are on an idle container in the stack `<app>_domains`. Connecting or deleting a
  domain replaces that container and leaves the app alone. Deleting the stack by hand cuts the domains off
  until one of them is checked again or the app is deployed again.
- An app that was deployed before this version, with an own domain, keeps that address on its own
  container until its next deployment. Until then, deleting the domain doesn't close it, and it can't be
  connected to another app: the panel says so in both cases. So after updating to this version, deploy
  every app with own domains once (`tetra domains list` names them), then run `tetra domains check` on
  each address.
- New apps can't have a name that ends in `_domains`. If an app from before this rule is called
  `<app>_domains`, it is left alone, and own domains of `<app>` can't be connected: the deployment log
  says that the name is taken. Remove that older app, or set one of the two up again under another name.
- **Going back to a version before `<app>_domains` existed:** remove those containers first. The older
  version puts own domains on the app's container again, and an address in two places can make the router
  refuse its routes:

  ```bash
  docker ps -a --format '{{.Names}}' | grep '_domains-route-1$' | xargs -r docker rm -f
  ```

  Own domains don't open until each app was deployed again with the older version. Addresses from the
  panel (`*.APPS_BASE_DOMAIN`) keep working.

## Mail

- One Mailcow serves every team (`MAILCOW_URL`, `MAILCOW_API_KEY`); each team sees and changes
  only its own mail domains. Its credentials never reach a team.
- In the console a domain's mail is its Mail tab (Domains, a domain, Mail): set up, DNS for
  mail, mailboxes, aliases, held messages and what people need to read their mail. "+ New",
  Mailbox adds one on any of the team's mail domains. The old `/mail` addresses lead to Domains.
- Mail goes only on a domain the team has under Domains: a Cloudflare zone that is it or holds
  it, or a verified address with exactly that name. The refusal never says which team has it.
  Mail domains that teams set up before this check aren't checked again.
- Each plan sets the most mailboxes a team may have and the mail storage it may give them
  (`max_mailboxes`, `mail_storage_mb`, under Platform admin, Plans, or
  `tetra plans edit <key> --max-mailboxes N --mail-storage-mb MB`). Migration
  `0013_plan_mail_limits` adds them with these defaults: free 1 mailbox and 1 GB, pro 25 and
  25 GB, business 200 and 200 GB. A plan with 0 of either has no mail. Lowering a limit takes
  nothing away; the team can't add more until it is under it.
- A team starts on the free plan. A platform admin puts it on another under Platform admin,
  Accounts, Change plan, or with `tetra tenants plan SLUG PLAN`. When the team has more apps or
  mail than the new plan allows, that is said first and needs a second yes (`--even-if-over`).
  Apps it already has keep the memory and vCPU they were given.
- `MAIL_WEBMAIL_URL` is the webmail address shown on the Mail tab. Empty hides the link.
  `MAIL_HOSTNAME` is the MX target, and IMAP and SMTP settings are shown only when it is set.
- "Add missing records" adds only records that are missing, and only in a zone kept here. A
  different record is left as it is, with a note to change it where the domain's DNS is kept.
- A password the panel makes is shown once and never stored or logged.
- Relay hosts (`/mail/relayhosts`) are for platform admins only.
- CLI: `tetra mail show <domain>`, `tetra mail records <domain> [--fix]`, `tetra mail usage`,
  `tetra mail mailbox add … --make-password`, `tetra mail mailbox edit … --new-password`,
  `tetra mail quarantine --domain <domain>`, `tetra mail backups` and `tetra mail restore` (see "Backups").
  MCP reads it with `mail_domain` and `mail_records`.

## Email from the panel

The panel sends its own email: links for a new password, invitations, and notices about accounts. It is not the mail
of customers' domains (see "Mail" above), only a sender.

To switch it on:

1. Make a mailbox for it at any mail server, for example `no-reply@` at your own domain, with a long password.
2. Put `CONSOLE_URL=https://<where people open the console>` in the server's `.env` and restart the panel. Links in
   messages start with it. Without it no message with a link is sent.
3. In the console open Platform admin, Email. Fill in the server, port and security (587 with STARTTLS, or 465 with
   TLS), the mailbox as user name and From address, and its password. Save, then "Send a test message": it goes to your
   own address and shows what the mail server said when it fails.
4. Switch on "Send email".

From the terminal the same is `tetra panel-mail show|set|test|log`; `set --password` asks for the password there and
never takes it as an argument. The setup is not available to AI apps.

What to know:

- The password is kept encrypted with `APP_SECRET` and never shown again. After `APP_SECRET` changes it can't be read:
  the Email section says "The password can't be read any more. Type it again."
- Messages wait in the table `outgoing_mail` and are sent by the scheduler (`SCHEDULER_ENABLED`), once a minute and
  right after they are queued. A failure is tried again after 1, 5, 15 and 60 minutes; a password link is given up
  after an hour, anything else after a day. "Last messages" in the Email section shows the last 50 with what the
  server said, never their text. Rows are deleted after 30 days.
- Sending without encryption works only to a server on the same machine (`localhost`).
- Another server needs the password typed again: the kept one is never sent to a server it wasn't typed for.
- A message goes to one plain address. An invitation names the address that invited, never a name people chose.
- A forgotten password: at most 3 links an hour for one person and 5 requests an hour from one address of the
  internet. A link works once, for an hour, and using it ends all sign-ins, API keys and connections of AI apps of
  that person. People who sign in only through their company's single sign-on get no link. A changed password or
  sign-in address ends the links asked for before.
- A team's invitations are mailed up to 20 in an hour; more are still made and their links shown.
- For good delivery the sender's domain needs SPF and DKIM at its mail server, as for any mailbox.

## Plugins

- Switch a plugin off for everyone under Platform admin, Plugins in the new console, or with
  `tetra plugins off <key> --platform`. Teams switch their own with `tetra plugins off <key>`. Both
  work at once, without a restart, and delete nothing.
- `PLUGINS_DISABLED=mail,ai` in `.env` switches plugins off for everyone and can't be undone in the
  panel. Use it in an emergency. It needs a restart. A name that doesn't exist is ignored, with a
  warning in the log.
- What customers run goes on while a plugin is off. Only cron jobs and uptime checks pause.
- Only platform admins see and change plugins (ADR 0020). For their own team, every plugin has a page under
  Settings, Plugins, with its switch, its settings and
  where it is in the panel. `tetra plugins settings <key> [setting=value]` does the same. A plugin names
  its settings in its manifest (`settings` of `PluginMeta`), and what uses one asks
  `app/services/plugin_settings.py`. Each team has its own. Migration `0020_plugin_settings` adds the table,
  and counts a check's failures in a row.
- Migration `0009_plugin_state` adds the table. It starts empty, and no row means on.

## Analytics

The panel counts what the router served, from the router's log. A site needs nothing for it, and there is nothing to
install.

- **Which apps count.** Each deployment gives the app's address the labels that make the router write its requests
  down (`LOG_LABELS` in `app/services/edge.py`). An app deployed before that starts with its next deployment. The routes
  of own domains are made again when the panel starts. Apps that don't go through the router aren't counted.
- **How.** Once a minute the panel runs `docker logs` for `EDGE_CONTAINER`, from the last line it read. The place and the
  numbers are saved together, so a restart neither loses nor doubles anything. The router's log must hold at least a
  minute: `scripts/install-edge.sh` keeps 3 files of 10 MB. One without a
  size limit would fill the disk, so the panel has nothing written down there and Analytics counts nothing. Then
  run `scripts/install-edge.sh --renew`: it makes the router anew on the same addresses, for which apps can't be
  reached for some seconds, and keeps the old one, stopped, as `tetra-caddy-before`. After that, restart the
  panel for own domains; an app's own address follows with its next deployment.
- **What is kept, and for how long**: sums per hour of all requests, robots, failures (500 and above), bytes and how
  long answers took; robots by name and failed addresses, up to 1,000 names an hour; and for each page a person
  opened, the page, the website they came from, country, kind of device, the time and a hash of the visitor. No
  addresses. Single page views stay for 90 days. At 03:17 UTC the finished days are added up
  (`app/modules/analytics/summing.py`), with the 200 most frequent names of each part, and the sums stay for a year.
  A team can keep less in the plugin's settings.
- **What a year can't say.** Narrowing down to a page, source, country or device needs single page views, so it goes back
  90 days. On a server with hundreds of thousands of views a month that takes some seconds; the answer is then kept for 5 minutes.
- **Countries and robots** come from two files in `app/modules/analytics/open_data/`: which addresses are in which
  country (DB-IP Lite, CC BY 4.0, whose name has to stay under the countries) and what robots call themselves
  (crawler-user-agents, MIT). Nothing is asked over the network. To renew them, download both as
  `open_data/NOTICE.md` says and run `scripts/make-analytics-data.py COUNTRIES.csv.gz ROBOTS.json`. Once or twice a
  year is enough. Behind Cloudflare its own word about the country goes first.
- **Against other log readers** (GoAccess, AWStats): requests, failures and bytes are the same. They count far more pages in
  modern apps, because every part a page loads by itself looks like one to them. Here only what the browser
  opened as a page counts.
- **The router's own log** holds visitors' addresses and browsers until its files are full and overwritten. What follows
  `?` is cut off before it is written, and cookies are left out by the router.
- **Page views and visitors** leave out robots, browsers that ask not to be tracked, and more than 200,000 pages a day
  of one app. Whose request it was comes from `Cf-Connecting-Ip`, else from the last address in `X-Forwarded-For`, so
  the web server in front of the router must pass that on.
- **Cloudflare's numbers** are read for own domains whose zone the team has, when somebody opens Analytics. They are
  for the whole domain and in whole days, and hold what Cloudflare answered without this server.
- **Switch it off** for everybody or one team like any plugin. Then nothing is counted.
- Migrations `0018_analytics`, `0019_router_requests` and `0034_analytics_sums` add the tables. The line that sites had before
  (`/static/count.js`) does nothing any more and can be removed from them.

## Usage

What apps and databases really use, measured by the panel (`app/modules/billing/measuring.py`). There is nothing to
install.

- **Memory and processor**: every five minutes one `docker stats` for all containers, added up by stack. Only stacks
  that belong to a team are kept, and nothing is kept about a team that has Usage off. When Docker can't measure
  one of a team's containers, not even when asked again, that round isn't counted for the team, and the log says so.
- **Disk**: once a day after 04:00 UTC, the volumes of one stack after another, by a container called
  `tetra-size-<stack>` (`IMPORT_HELPER_IMAGE`) that can only read them, without a network. A stack that takes longer
  than 15 minutes stays unknown that day. After a restart it goes on with the stacks that have no size yet. Images and folders of the server aren't in it.
- **Traffic** is what Analytics counted, so with Analytics off it is unknown. **AI** is what the team was charged.
- **What is kept**: sums per hour for 90 days (`usage_hours`) and per day for a year (`usage_days`), added by
  migration `0025_usage`. What an app used stays when the app is removed, and is shown as "Removed since".
- **Traffic of removed apps** is copied to `usage_removed_traffic` when Analytics forgets an app, so the team's
  total stays. It goes as old counts do, with Analytics' own setting.
- `None` is unknown and never shown as 0. An app that didn't run used 0, and one
  that was just added is unknown until its first round. Its average counts from the hour or day in which it first ran.
- Numbers start with the first round after the update; there is none from before. Hours and days are in UTC.
- A project's Overview and an app's show the last 24 hours of the same numbers, in every environment except previews.
- CLI: `tetra usage [--period 24h|7d|30d]`, and `--account <slug>` for platform admins.

## LLM models

The page "LLM models" (from the plugin `ai`) lists the AI models that the panel offers. A platform admin enters an ordinary
OpenRouter API key there, or with `tetra ai source set`. A management key is refused, since it can't ask models. The key is
checked with a request that costs nothing, kept encrypted with `APP_SECRET`, and never shown again.
`OPENROUTER_RUNTIME_KEY` from the server's settings is used until a key is entered.

Nothing is on at first. Platform admins switch models on, there or with `tetra ai on ID`; everybody else sees only those.
A model without a fixed price can't be switched on, because a spending limit couldn't hold. The list is read anew every ten
minutes. One that is on and disappears from it stays in the list of platform admins, to be switched off. Removing the key
keeps which models are on.

Teams aren't told where the models come from: what they get says neither the source's name nor its own models.

### Asking them

Apps ask at `BASE_URL/ai/v1`, in the form of OpenAI's API: `GET /models`, `POST /chat/completions` (also as a stream) and
`POST /embeddings`. Each app uses a key from its project's AI access. The key starts with `tai_`, is shown once, and has a
monthly limit. It needs `ENABLE_PROVIDER_ACTIONS=true`, and the account let in under "Who may use them" (or with
`tetra ai accounts on ACCOUNT`). The platform's own account always may. Let in only accounts of your own: OpenRouter's terms
forbid selling access on, unless it agrees in writing. Keys that OpenRouter made before still work, at its own address.

- **The limit.** Before a request is sent, the most that it can cost is held back from the key's month; afterwards the true
  cost is charged and the rest let go. A request that could pass the limit gets 402. One that doesn't say how long its answer
  may be gets as much as the limit affords. Restarting the panel lets go of everything held, and requests cut off by it aren't
  charged to the key. So set a limit on the key at OpenRouter as well.
- **An answer that breaks off** without a word about its cost is charged with the most that it could have been.
- **Settings that a model doesn't know** are left out. Tools and forms of answers that it can't give are refused.
- **Who hangs up** pays for the whole answer, because the source charges for it.
- **Refused** is whatever would choose another model, buy a web search, or send files, sound or video.
- **Kept** are the model, the number of tokens, the cost and the time, in `ai_usage_events`. Questions and answers are neither
  stored nor logged.
- **How much at once:** 120 requests a minute and 10 at the same moment for a key, and 50 at the same moment in all.

A proxy in front of the panel has to let 10 MB through, not buffer `/ai/v1/`, and wait for an answer for some minutes:

```nginx
location /ai/v1/ {
    proxy_pass http://127.0.0.1:8088;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    client_max_body_size 10m;
    proxy_buffering off;
    proxy_read_timeout 900s;
}
```

## AI apps (MCP)

Each person can connect their own AI apps, such as Claude, at `{BASE_URL}/mcp`: Your account → AI apps, or
`tetra mcp connect NAME`. The address must be reachable from the internet over HTTPS on port 443, because Claude
connects from Anthropic's servers.

An app connects by signing in, or with a key. For signing in, set `CONSOLE_URL` to the console's public HTTPS address
beside `BASE_URL`: that is where people are asked. Without it the addresses for signing in answer 404 and only keys
work. Nothing has to be changed in nginx. On a server that is there already, add it to `.env` before the deploy, or
restart with `systemctl restart tetra-host`. Then `{BASE_URL}/.well-known/oauth-authorization-server` answers 200.

- **How it goes**: the app reads `{BASE_URL}/.well-known/oauth-protected-resource/mcp` and
  `{BASE_URL}/.well-known/oauth-authorization-server`, sends the person to `{CONSOLE_URL}/connect`, and trades the code
  it gets back for tokens at `{BASE_URL}/oauth/token`. The panel reads who the app is from the app's own https address,
  so the server must be able to reach public addresses on port 443. Apps can't register themselves.
- **How long**: a code 60 seconds, an access token an hour. A connection ends when it is disconnected, after 90 days
  without use, when the person sets a new password with a link from "Forgot your password?", and at the latest after a
  year.
- **Pausing**: while the plugin is off, or a team is stopped, `/oauth/token` answers 503 and connections go on
  afterwards. Taking `CONSOLE_URL` away stops new connections and renewals.
- **`none` is the only way listed for an app to prove itself**. ChatGPT and Claude choose one that both sides list, and
  ChatGPT prefers `private_key_jwt`, which the panel doesn't check. Don't list it before it is checked.
- **Going back to a version from before signing in**: such connections stop working and come back with the next deploy.

- **Switch it off** for everybody under Platform admin → Plugins → AI apps, or with `PLUGINS_DISABLED=mcp`. Every
  key and connection stops at once and works again when it is on. An owner can't switch it off, only cut people off one by one.
- **Cut one person off**: Settings → Members → Disconnect, or `tetra team disconnect-ai MEMBER_ID`. Removing the
  person from the team does it too.
- **See what an AI app did**: Activity and the audit log say "through" and the app's name. `mcp.ended` there means that
  an old code or token was used again, so somebody else may have had it, and the connection was ended for both.
- **Limit**: `API_RATE_LIMIT_PER_MINUTE` counts for each key or connection, as it does for API keys. The panel reads the
  descriptions of at most 10 apps in 5 minutes for each person.
- At most 16 tools run at a time, 4 for each person; more wait their turn.
- **Platform admins**: their AI apps work in their own team only, never in other teams or in platform admin.
- **Going back to a version from before AI apps**: restore the database backup too, as `scripts/deploy.sh` says.
  That version doesn't know the two kinds of keys and would accept an AI app's key for the whole API.

## Trying Hugging Face

Before the Hugging Face plugin is built, its owner runs one paid try (expected cost under $1) to
answer what Hugging Face's documentation leaves open. First:

1. Add a way to pay at huggingface.co.
2. Create a token there that may only manage and call Inference Endpoints.
3. If a machine is shown as not available to the account, ask Hugging Face for quota.

Then, on any computer with this repository and its `.venv`:

```bash
HUGGINGFACE_TOKEN=… HUGGINGFACE_NAMESPACE=… .venv/bin/python scripts/huggingface_trial.py
```

Without `--yes` it only names the cheapest text model in the US and its price, and starts nothing.
With `--yes` it starts that model on one machine, waits until it runs (up to 20 minutes), sends one
request with the token and one without, and deletes the model again, also after an error or
Ctrl-C. `--gpu` does the same with a model on a graphics card (about $1). The findings go to
`trial-result.json`, without the token and without the model's answers. Check
https://endpoints.huggingface.co afterwards that nothing is left.

## Runtime hardening

- Keep the app behind `nginx` or another TLS-terminating proxy.
- Use a non-default `APP_SECRET`.
- Enable secure cookies and HTTPS redirect in production.
- Keep provider action toggles disabled until credentials and permissions are verified.

## Production environment contract

- Set `APP_ENV=production`.
- Set `BASE_URL` to the public HTTPS origin, for example `https://panel.cloud-industry.com`.
- Ensure the `BASE_URL` hostname is included in `ALLOWED_HOSTS_RAW`.
- Set `SESSION_HTTPS_ONLY=true` in production.
- Set `FORCE_HTTPS_REDIRECT=true` when the app is served behind the TLS-terminating proxy.
- `scripts/check-production.sh` enforces these settings before `systemd` starts the app.
