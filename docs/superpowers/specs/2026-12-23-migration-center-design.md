# Migration Center, step 1: Coolify apps on this server

Status: approved by the owner on 2026-12-23. Not built yet. What changed since is under "Since then".

## Since then (2026-12-25)

- The list of what can move also shows sites from Plesk: `2026-12-25-sites-from-plesk-design.md`.
- A move goes to an account that is chosen or made on the spot: `2026-12-25-accounts-design.md`.
- Apps have pages, kept data and backups of their own now. The backups that a move makes stay separate, because they are of the old app, not of one in Tetra. The next free Alembic number is used.

## Why

Tetra Host should make it easy to leave Coolify and Plesk: "Bring your existing hosting. Keep your websites,
databases and email." It is a lasting part of the product, not a tool for one move. The first customer is the
owner's own server. The importer already moves an app safely, but only from the command line, one app at a time,
by an ID the operator has to look up, and for most apps with a manual nginx edit while the site is down.

## The whole road

Each step gets its own design. This document covers only step 1.

1. **Coolify apps on this server, from the panel.**
2. The rest of Coolify: standalone databases and the apps that use them, addresses split by path, password
   protection at the proxy, deployment from Git afterwards.
3. PHP and WordPress hosting in Tetra, which Plesk sites need to land on.
4. Plesk sites: files, databases, DNS, cron jobs. Certificates are issued anew.
5. Plesk mail, after the public mail ports have moved to Mailcow.

Later: sources on other servers, cPanel, DirectAdmin.

## Goals of step 1

- A platform admin sees every Coolify app on this server, whether it can move, and if not, why. About four in ten
  can move with this step; the others say what they wait for.
- One app goes through check, backup, trial, switch and finish in the panel, with its log.
- Visitors are switched, checked and switched back by the panel. No manual nginx edit.
- Every move that was ever started stays visible, with who did what.
- `tetra import` does the same as the panel.

## Not in step 1

- Anything of steps 2 to 5, sources on other servers, and moving several apps at once.
- Use by teams. Only platform admins see it, because it reads every app on the server.
- Bringing back data written after the switch. A roll back returns to the data from before it, and says so.

## Would make it a failure

- A site stays down because a step failed or the panel restarted halfway.
- An app is switched without a backup that was proven to work.
- The panel gets more rights on the server than it has.
- It becomes a way around somebody's login: an app that asks for a password today is open after the move.
- A trial changes anything of the live app.

## What was found on the server (2026-12-23, read only)

- A few dozen Coolify applications with containers, some standalone databases, and a leftover folder without
  containers in `/data/coolify/applications`.
- Docker labels hold each app's name and Coolify project (`coolify.resourceName`, `coolify.projectName`),
  so finding apps needs no Coolify key.
- About four in ten can move with this step: most through nginx, some with a port of their own. The others have
  addresses split by path or a password at Coolify's proxy, use a standalone Coolify database, have no address to
  compare, have an address that isn't in nginx or leads elsewhere, miss an image, or use a folder outside the app.
- Every app that is reached through nginx has nginx files of its own; none is shared with another site. They are
  in `/etc/nginx/conf.d` and in Plesk's `/var/www/vhosts/system/<domain>/conf/vhost_nginx.conf`, which is only a
  part that Plesk's generated file includes, so the site's names are in the generated file.
- No app names another app's containers in its settings.
- Coolify cleans up Docker every night. It spares stopped apps, but deletes networks that no running container
  uses, so a stopped app may not start again until its network is back.
- Disk use moves a lot with that cleanup, and the apps' volumes are a large part of the disk.
- One app has a trial copy, made by hand before this design.

## Approaches

**Where it lives**

1. **Grow the `importers` plugin (chosen).** Its states, trial, switch and roll back work and are tested. The
   panel, discovery, backup and visitor switching are added around them.
2. A new plugin beside it: two places that move apps, and existing runs would have to be carried over.
3. A separate application: against ADR 0007 and the owner's wish.

**How visitors are switched**

1. **A small root helper that changes nginx (chosen).** Based on `scripts/nginx-repoint.sh`, which already does
   this by hand. The result no longer depends on Coolify. It has to be installed once as root.
2. A route file in Coolify's proxy. No root helper, but every moved app would still need Coolify's proxy, and
   nginx would have to change anyway before Coolify can go. It also writes to Coolify, against ADR 0018.
3. Leave it manual. The site is down until somebody edits the file, so a button would be a trap.

## How it works

### The plugin

The key stays `importers`, so the API (`/api/v1/importers`), the CLI (`tetra import`), saved switches and old
runs keep working. Its label becomes "Migration Center", and it gets one section under Platform admin. Switching
the plugin off hides it and refuses new steps; a step that already runs is finished.

Everything that knows Coolify (finding, reading, stopping, starting, asking for the live answer) sits behind one
small interface in the plugin. Plesk and other servers will be further versions of it. Nothing is made more
general than Coolify needs now.

### Finding and checking

The list is read from Docker labels and the Coolify folder each time it is opened, and never changes anything.
For each app: name, Coolify project, addresses, services, state of its move, and one of:

| Result | When |
|---|---|
| Can move | Nothing below applies |
| Can't move yet | An image is missing; no address to compare; an address isn't in nginx, leads elsewhere, or its nginx file also serves other sites; addresses split by path; a password, header or redirect rule of Coolify's proxy that Tetra wouldn't keep; a standalone Coolify database or another Coolify app is used; a folder outside the app, or an external volume |

An app uses a standalone Coolify database when one of its variables names that database's container. Values of
variables are never shown. Proxy rules that nginx already does (to https, compression) don't count, and a plain
redirect between a name and its `www` form is carried over. Any rule the check doesn't know stops the move.
Sizes are measured when a move is planned, not for the list, because that is slow.

### The steps of a move

| Step | What happens | Site |
|---|---|---|
| 1. Plan | Choose the team and the name in Tetra. Shows services, volumes, sizes, addresses, space needed, warnings | Up |
| 2. Back up | Postgres, MySQL and MariaDB with their own dump tool; every other volume and the app's files as archives; the nginx files. Each with a checksum | Up |
| 3. Trial | A copy starts beside the live app **from the backup**, without background workers, and is compared | Up |
| 4. Switch | See below. Needs a person's confirmation | Down while data is copied |
| 5. Watch | The old containers stay, stopped. Roll back is one button. Suggested for 7 days | Up |
| 6. Finish | Removes the old containers, keeps their volumes. No roll back after this | Up |

Because the trial starts from the backup, a trial that passes shows that the backup can be restored. A trial
belongs to one backup: a new backup needs a new trial. The exact data at the moment of the switch stays in the
original volumes, which no step changes or deletes.

The trial has volumes, folders and a network of its own, and every port of it is open only on the server itself,
also for apps that publish theirs. It has the app's real keys and can reach the internet, so opening it may send
mail or charge something. The panel says this before the trial starts.

**Comparing** looks at `/` on every address, and up to 10 more paths the admin may add: the status, where it
redirects to and the kind of content must match the live app.

**The switch**, in order: compare the live app again; stop it; copy its volumes and folders into empty ones;
start it in Tetra; compare on its own port; point nginx to it through the helper; compare through nginx, on its
real addresses. If anything fails, nginx is put back, the old containers start again, and the run says what went
wrong. Apps with a port of their own keep that port and skip nginx.

The switch is offered only when: a trial of the newest backup passed; that backup is at most 24 hours old; and
automatic deployment in Coolify is known to be off, or the admin confirms that they switched it off. Otherwise a
push could start the old app again. The admin types the app's name to confirm. The panel shows the expected time
offline, from the size of the data and how long the backup took.

**While watching**, the team can use, restart and read the app, but not delete it or move it to another project.
Those come back with Finish, and the panel says so.

**Roll back** starts the old containers. If Coolify's network or the containers are gone, they are made again
from the saved compose file and the images that are still there. Finish also removes the trial and its data.

### When something stops halfway

- One step runs at a time on the whole server; others are refused with the name of the one that runs.
- Each part of a step is written down before it starts. When the panel starts and finds a step that was
  interrupted: a backup or trial is marked failed; a switch or a roll back is brought back to Coolify, nginx
  included; a finish is checked and left live.
- Before a backup, a trial and a switch, the panel checks that the disk keeps 20 GB free afterwards. If not, it
  refuses and says how much is missing.

### Backups

Kept in `data/import-backups/<run>`, readable only by the panel's user. Variables stay encrypted, as they are on
the run today. The panel shows the size. They are never deleted by themselves; an admin deletes one after the
move is finished or given up, and is asked first.

### The root helper

The panel runs without root and with `NoNewPrivileges`, and that stays. It is in the `docker` group, which in
effect already reaches the whole server; the helper doesn't make that better or worse. What it does is keep a
mistake in the panel from breaking nginx. It is installed outside `/opt/tetra-host`, owned by root, so the panel
can't change it. A systemd path unit starts it when the panel puts a request in `data/route-requests`:

- **check**: for a list of hostnames, which file serves each and whether it may be changed. Changes nothing. The
  list of apps uses this.
- **route**: for one app, each hostname with its loopback port from 9200 to 9899, or with the other hostname of
  the same request it redirects to.
- **back**: undo the last route of that app.

It trusts nothing in a request:

- It finds the files itself, only `/etc/nginx/conf.d/*.conf` and Plesk's `vhost_nginx.conf`, by the names in
  the site that includes it.
  It follows no links and takes no path from the request.
- It changes only where a site that points to Coolify's proxy leads (its `proxy_pass` with the `proxy_ssl_` lines
  that belong to it) and adds the `www` redirect, and only in files whose sites are all in the request. Otherwise
  it refuses.
- It keeps a copy, runs `nginx -t`, reloads, and puts the copy back if the test fails. "Back" restores only
  copies it made itself, and only if the file wasn't changed by somebody since; otherwise it refuses and says so.
- It writes its answer where the panel can read but not change it.

If the helper isn't installed, apps that need it show "Can't move yet" with that reason. `scripts/` gets an
install script; `check-production.sh` reports whether the helper is there. Installing it on the server is a
separate step that needs the owner's yes.

### Who may do what

- Platform admins only, on every endpoint. A run belongs to the team chosen in its plan; platform admins see all.
- Every step and refusal is in the audit log with the person's name.
- CLI: `tetra import sources` lists the apps; the present commands get backup, extra paths and team.
  `cutover` asks for the name too, or takes `--yes` with it.
- MCP: reads only (apps, runs, one run with its log). No agent can start a step.

## The screens

Platform admin, Migration Center:

    Migration Center
    Move apps from Coolify on this server to Tetra.

    24 apps    1 moved    9 can move     14 can't yet                  [Search] [All v]

    App                    Addresses                 State
    harbor-shop            harbor.example +1         Trial passed, not backed up    [Open]
    north-studio           ...                       Can move                       [Plan]
    old-tools              ...                       Can't move yet: own database   [Why]
    queue-worker           none                      Can't move yet: no address     [Why]

    Earlier moves
    harbor-site            finished 18 Nov by ...

One move:

    harbor-shop                                                  [Switch visitors]
    Plan  ->  Back up  ->  Trial  ->  Switch  ->  Watch  ->  Finish

    Comparison      live      trial
    /               200       200        same
    /pricing        200       200        same

    About 1 minute offline. Backup: 40 MB, 12 minutes old.
    Log (as it happens)

The figures in both sketches are examples. Buttons that remove something or take the site offline ask first. The
look follows the console's cards, tables and badges. The log uses the new log view if that has landed.

## Runs from before

- A finished run shows as finished. Several runs of the same app show as one app, with the newest first and the
  earlier ones in its history.
- An open trial from before has no backup, so it needs steps 2 and 3 before it can be switched, in the CLI
  too. The upgrade itself touches no container.

## Checking it

- Tests use stand-ins for Docker, nginx and Coolify; none reaches a provider. Each way a switch can fail and each
  place the panel can stop has a test that ends with the old app answering.
- Tests also cover: a password at the proxy, addresses split by path, a folder that exists already (today's copy
  puts it inside itself), a published port in a trial, and a network that is gone at roll back.
- The helper is tested with real nginx files copied into the tests with invented names: one site, several sites,
  a Plesk file, a link, a changed file, a failing `nginx -t`.
- Both console suites, phone and desktop, light and dark, by keyboard.
- The first real move is an app with no volumes and one container. Then one app with a database. Each switch
  on the server needs the owner's yes.

## Calls made while writing this, for the owner to check

- Apps with a password or paths at Coolify's proxy wait for step 2. Moving them without that would open them up.
- A trial starts from the backup, and databases are backed up with their own dump tool, not by copying live files.
- Switching needs a trial from a backup of at most 24 hours old. Backups are only deleted by a person.
- Deleting or moving an app is locked until Finish.
- One root helper is installed on the server, for nginx only.

## Left to the builder

File names, the shape of the endpoints and tables (new columns by an Alembic migration), how the archives are
compressed, how often the page refreshes, exact wording within the console's rules.
