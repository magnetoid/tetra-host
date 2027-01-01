# Logs that stay, in one place

Status: approved on 31 December 2026: VictoriaLogs as a plugin, 14 days and 10 GB.

## Why

An app's log is read straight from Docker. Docker keeps the newest 30 MB of a container and throws the log away with the
container, so when a new version takes over, what the old one wrote is gone just when somebody asks why it broke. One
page shows one app and at most 5000 lines, so a request that goes through three apps is read on three pages.

**It works when** somebody can find, a week later and in under a minute, what any part of a project wrote in the minute
before a failure, also in a version that no longer runs.

## Goals

1. What every app and database of a project writes is kept for 14 days, whichever version wrote it.
2. One place in a project shows all of it together: live, by time, service and level, and searchable.
3. The requests to a project's sites are there too: page, answer, time taken. No visitor's address.
4. The audit log says who signed in, deployed, rolled back, and changed variables or settings, also through AI apps.
5. Platform admins read the logs of the panel and the server in Platform admin.
6. The same from the console, `tetra` and AI apps.

**Not here:** metrics and graphs, traces, errors (GlitchTip does those), sending logs to a customer's own system, logs of
mail, copies of logs in Backups.

**It must never** show a team another team's line, stop an app because the log store is full or down, or need a script
line in anybody's app.

## Approaches

| | For | Against |
|---|---|---|
| **VictoriaLogs, filled by Vector** (chosen) | One program each. Searches text fast, follows live, has limits for days and disk. Apache 2.0 and MPL 2.0 | Two more services on the server |
| Grafana Loki | Better known | Uses more memory in published comparisons. AGPL 3.0 |
| In the panel's own database | Nothing new to run | Slow search, a big database to back up, much code of ours |

## How it works

```
app -> Docker writes a file -> Vector reads the file -> VictoriaLogs <- the panel asks <- console, tetra, AI apps
router's log -> the panel (as today, once a minute) -> VictoriaLogs
```

- **Vector reads files, not Docker.** Docker's socket would give it power over the whole server. It gets the folder with
  the containers' logs, read only, remembers how far it read, and goes on there after a restart.
- **Which app a line is from.** When the panel starts a stack, it asks Docker to write the stack's and the service's
  name beside every line (the `labels` option of the `json-file` driver, set by us in the Compose text; people can't
  set it). Vector drops every line without them, so nothing of mail, of the panel's neighbours or of stacks that
  aren't ours gets in. An app that runs already joins with its next deployment or restart by the panel, and its page
  says so until then.
- **Who may read.** VictoriaLogs knows no teams. It listens on the server's own address 127.0.0.1 with a password, in a
  network that no app is in. Only the panel asks it. For every question the panel finds the project's services in its
  own database and puts their stacks into a filter of its own. What a person types is only ever a quoted text to look
  for, never a piece of the query language.
- **From when.** A stack's name can go to somebody else after its data is deleted. So nothing is shown from before the
  service was added to this team, and deleting an app's data deletes its lines too (`app/services/removals.py`).
- **When it's full or down.** Apps don't notice. Vector waits with a small buffer on the disk. Old days go first.
  The Logs page falls back to what Docker has and says so.
- **An app that writes too much** is cut to 1000 lines a minute on average, and a line in its log says how many were
  left out. One loud app can't push out what the others wrote.

`app/modules/logs/` is the plugin (`logs`, off until the store is installed). `app/services/log_store.py` is the only
code that talks to VictoriaLogs, through `app/services/http.py`. `scripts/install-logs.sh` puts both services on the
server with fixed versions, like `install-edge.sh`. Compose text gets the option in one place, beside
`apply_resource_limits`. The level of a line is decided by `app/services/app_logs.py`, as today.

## What people see

Logs and activity stay on one page of the project, as the owner asked earlier. Activity gets three views:

```
Shop / Activity                 [ Changes | Logs | Requests ]

[ Search            ]  All services v   Any level v   Last hour v        Live *   Download

14:05:11  web       ERROR  Could not connect to database
14:05:11  database  info   the database system is shutting down
14:05:09  web       info   POST /checkout
          web: version "New checkout" went live 14:02
```

- **Logs.** Newest at the bottom, live unless paused. A click on a line opens it with the lines around it, from all
  services. Deployments are marks between the lines. Search ignores capitals. The address holds what was chosen, so it
  can be sent to a colleague. "Download" gives what was found, up to 50,000 lines.
- **An app's own Logs tab** is the same with that app chosen. "Any time" now really goes back 14 days.
- **Requests.** Time, address, page, answer, milliseconds; "Only failed" and "Slower than 1 second". What follows "?"
  isn't kept, since it can hold passwords and email addresses.
- **Platform admin, Logs.** The panel's own log by request, and the server's (Docker, router, sign-ins over SSH).
- **Settings of the plugin,** for platform admins: how many days (7, 14, 30) and how much disk (default 10 GB).

Everybody who can see an app's log today sees these. `tetra logs PROJECT [--app] [--search] [--level] [--since]
[--follow]`, and the AI tools `search_logs` and `show_requests`, only to read.

## Order

Each step is a pull request of its own, and each deployment needs the owner's yes.

1. **The audit log is complete.** Needs nothing new on the server, so it comes first.
2. **Kept logs:** the two services, the plugin, the Logs view and tab, `tetra logs`, `search_logs`.
3. **Requests.**
4. **Platform admin, Logs.**
5. **Alerts,** such as "more than 20 errors in 5 minutes", through the messages of the "needs attention" package.

## To find out in a trial before step 2

- That Docker writes the labels into every line on the server's version, and what SELinux or rights say about the folder.
  If not: Vector asks Docker through a proxy that allows only reading.
- How much memory both take with all containers. The limits start at 512 MB and 256 MB.
- That a filter of ours can't be left by a quoted text (quotes, backslashes, line breaks), as a test that stays.

## Checks

- Two teams, same words in their logs: neither finds the other's, by project, app, search, live, download, CLI or AI tool.
- A name used again by another team shows nothing from before.
- Store stopped, disk full, Vector stopped for an hour: apps run, the page says what is missing, nothing is read twice.
- A real Docker in CI: two versions of an app one after the other, and the first one's lines are still found.

## What the owner decides

1. 14 days and 10 GB to start with.
2. Whether members of a team see Requests and Logs like owners do. As today: yes.
