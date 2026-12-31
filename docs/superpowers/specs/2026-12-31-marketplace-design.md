# Marketplace: a large catalogue, and any app from a link

Status: approved on 2026-12-31. Step 0 is built. The owner's words on 2026-12-31: "a huge apps marketplace", with "things from
GitHub, Docker and other sources that are compatible". Of three ways the owner chose the second, "catalogue and link".

## What and why

A page of its own where a team finds an app, sees what it is, and starts it in a project. What isn't in the catalogue
is added by pasting a link: a Docker image, a GitHub repository, or a Compose file.

Today the panel ships 354 templates behind "+ New service". About 285 can be installed. The list is flat, has 38 categories
that repeat each other, and shows versions of one app ("with MySQL", "with PostgreSQL") as apps of their own.

**Goals**

- Several hundred more apps, each one known to pass the panel's own safety check before anybody sees it.
- An app that isn't in the catalogue can be added by a person alone, or they learn in plain words why it can't.
- Every app has a page: what it does, what it needs, which version, where it comes from.
- An installed app can be brought to a new version, with a copy made first.

**Not goals**

- Selling apps, reviews with stars, and apps by outside vendors (phase 10 of the roadmap).
- Reading somebody else's catalogue while the panel runs. A change of theirs would reach people unseen.
- Weakening the safety check so that more apps fit. An app that needs the Docker socket or the whole server stays out.

**It would be a failure if** a pasted link let one team reach another team's apps or the server, or if half of the
catalogue didn't start.

## Ways that were weighed

| Way | For | Against |
|---|---|---|
| Only a large catalogue | everything is checked beforehand | what is missing can't be installed |
| **Catalogue and link (chosen)** | the same, and nobody waits for us | links need stricter rules |
| Reading other catalogues live | always new | nobody has looked at what is installed |

## Where the catalogue comes from

Only sources with a licence that allows it. Their licences and names go into `app/catalog/NOTICE.md`.

| Source | Size on 2026-12-31 | Licence |
|---|---|---|
| Coolify | about 400, the origin of today's 354 | Apache 2.0 |
| Dokploy templates | 852, about 600 with names we don't have | MIT |
| CasaOS app store | 183 | Apache 2.0 |
| CapRover one-click apps | several hundred, to be counted | Apache 2.0 |

Runtipi (GPL 3.0) and Umbrel and Easypanel (no open licence that GitHub recognises) aren't used, neither files nor logos.

A maintainer's tool, `scripts/catalog/`, turns each source into our format. The panel itself fetches nothing, as today.
It leaves out, with a written reason for each: what `why_refused` refuses, what has no image for the server's kind of
processor, and doubles An image without an exact version, as about a
third of today's, is pinned to the digest it had when the tool looked, and the page shows that day in place of a version.
When two sources have one app, ours stays, then the order of the
table. The number that remains is what we say on the page. It isn't promised here: 800 is a guess.

**Three words about each app**, shown on its page:

- *Tried*: it was installed on a real Docker, answered at its address, survived a restart and was removed cleanly. CI does
  this for a part of the catalogue every night, so that each app gets its turn about once a month, and for every app that a
  pull request changes.
- *Checked*: it passed the safety check, but hasn't been tried, or trying it failed for a reason outside the app.
- An app that fails twice when tried is hidden until it is mended. The maintainer sees the list.

At the start only *Tried* apps are on the first page. *Checked* ones are found by search and by category.

## The page

`Marketplace` in the left menu, for owners, admins and members. Members see it and can't install, as today. The menu has
a list of plugins that may add to it (`MENU_ALLOWED`); `templates` joins it. The plugin's key stays `templates`, so that
switches and settings that exist keep working. Its label becomes "Marketplace". "App from a template" in "+ New service"
leads to the same page with the project already chosen.

```
Marketplace                                   [ Add from a link ]
[ Search 812 apps                                             ]

All  Websites  Shops  AI  Automation  Files  Chat  Analytics ...

Popular
[logo] WordPress        [logo] n8n            [logo] Nextcloud
       Websites, blogs         Automation            Files, calendar
```

- **Categories**: about fourteen of ours in place of 38. A source's category is mapped by the tool, and an unknown one is
  an error of the tool, not a new category.
- **One card for one app.** "WordPress with MySQL" and "with MariaDB" become a choice on the app's page, with one
  recommended. Addresses of today's templates (`slug`) keep working for the API, the CLI and AI apps.
- **An app's page** has its description, a link to its own site and documentation, the version, its parts ("the app and a
  PostgreSQL database"), the memory all its parts may take together, *Tried* or *Checked*, the source and licence, and
  "Install".
- **Popular** is a list we keep by hand. Nothing is counted about people.

Installing asks for a project, a name and an address, as today, and new: the **settings the app needs** (an email, a
language, a key of another service), taken from the template. Passwords are made by the panel. They are shown once, right after the
installation. As for every app, a secret isn't shown again later; it can be given a new value.

## Add from a link

One field. What was pasted decides what happens, and nothing is started before the person has seen the answer.

| Pasted | What the panel does |
|---|---|
| `nginx`, `ghcr.io/owner/app:1.2`, a Docker Hub page | reads the image's own description: ports, folders it keeps, start command, size, processor |
| A GitHub repository with a Compose file | reads that file. Images that are published are used |
| A GitHub repository with only a Dockerfile, or neither | says it can be deployed from Git, and leads to "App from Git" with the repository filled in |
| The text of a Compose file | reads it |

The answer is a page like an app's own: "This can run here", with ports, folders and variables to fill in, or "This
can't run here: it asks for control over Docker, and with it over every app on the server." The reasons are those of
`why_refused`, which people see today.

Not in this step, and said in words: a Compose file that builds its images itself, private images that need signing in,
other Git hosts than GitHub.

**Who may use links.** The roadmap says that strangers' apps don't run beside the panel's own database before each customer
is kept apart (phase 7). So links are on for the platform's own team only, and a platform admin switches them on for an
account they trust, on that account's page in Platform admin. The catalogue is for everybody, as today.

**Rules that are stricter than for the catalogue**, because nobody looked at it before. The panel doesn't pass the pasted
text on. It reads from it only what is listed here and writes a Compose file of its own:

- *Image*: from a known public registry (Docker Hub, `ghcr.io`, `quay.io`, `registry.gitlab.com`, `public.ecr.aws`), pinned
  to its digest. Never one that was built on this server, and never with a variable in its name. So a link can't take
  another team's image, or make the server ask an address inside its own network.
- *Variables*: `${...}` only among the values of `environment`, and filled in by the panel itself, not by Compose.
- *Folders*: named volumes and small files only. Nothing that names a folder, `volumes_from` or another container.
- *Names*: the panel names services, containers and networks itself. An app can't call itself like somebody else's and get
  its visitors. Labels are dropped.
- *Limits*: all parts together share what the plan gives one app. Limits in the text can only lower it. The number of
  copies, logs, shared memory and open files have a ceiling.
- *Network*: only the app's own and the router's. Docker's shared network is refused.
- *Ports*: none of the server's. The web port goes through the router; others are taken out, and the page says so.
- *Size*: at most 100 KB and 15 services, no YAML aliases that grow, a time limit for reading.
- Links to files only at `github.com`. The panel makes the real address itself and follows no redirect elsewhere.
- What was shown is what starts. The check is done again at the installation, on the file the panel wrote.
- The number of apps in the plan counts, and the audit entry holds the link.

Keeping customers fully apart from each other and from the server is phase 7. Until then links are for trusted accounts.

An app added this way isn't put into the catalogue. It is an app of that team.

## After the installation

- What was started is **kept with the app**: the Compose text, the image digests, the variables (encrypted, like other
  variables) and where it came from. Today only the name of the template is kept. Without this neither changing a variable
  nor updating is possible. Apps installed before get theirs from the running containers where that can be read, and are
  otherwise shown as "can't be updated here".
- **Variables** can be changed on the app's page, as for apps from Git.
- **Update**: the app's page says that the catalogue has a newer version, with a link to what changed. "Update" makes a
  copy first (files and databases, by the Backups plugin), starts the new version, and checks that it answers. If it
  doesn't, the old version and the copy come back. The app is closed for visitors from the copy until the check, usually a
  few minutes, so that nothing written in between can be lost; the page says so first. Without a copy there is no update. Jumps over a big version of a
  database (PostgreSQL 16 to 17) are never offered, because they need more than a new image.
- Nothing updates by itself at first. An automatic update can come later as a switch for each app.

## How it is built

- `app/modules/apps/` stays the plugin. The catalogue's files move from one JSON with everything into one small file for each
  app under `app/catalog/apps/`, so that a change can be read in a pull request; a list for searching is built from them.
- Reading images and links is a service of its own, `app/services/app_links.py`. It uses the registries' own interface and
  not Docker, so that looking at an app downloads none of it.
- **`why_refused` is made stricter first.** It judges a file by what Compose makes of it: variables only where they change
  nothing about what an app reaches, only volumes of its own, only services of the same file. It has to be right before
  hundreds of files from outside go through it.
- **34 templates that are offered today are refused by Compose** (counted in step 0, listed in
  `tests/test_compose_guard_real.py`): 22 need a setting that the panel doesn't ask for, 12 are written for another panel.
  Step 1 doesn't offer them, step 2 brings them back.
- Files that an app brings along (about 25 templates of today and many of Dokploy's): the panel puts them into the app's volume
  before the start, at most 64 KB each. They never touch a folder of the server.
- A new table for what was installed, by an Alembic migration that works on SQLite and PostgreSQL.
- Console, CLI and AI apps get the same: `tetra apps search`, `show`, `add LINK` (`--check` only looks), `update`. AI apps
  may search and look; installing asks for confirmation as today.
- The console's sample backend answers the same.

## Order

Each step has a plan, a pull request and a yes of its own.

0. **The safety check is mended**, a small pull request of its own.
1. **The page**: our categories, one card for one app, an app's page, search. With today's apps.
2. **What was installed is kept**, variables can be seen and changed, and apps may bring files.
3. **The large catalogue**: the tool for the new sources, and the nightly trial in CI.
4. **Add from a link.**
5. **Updates** with a copy first.

Step 3 needs 2, because most of the new apps ask for settings or bring files. Step 4 needs 2 as well. Before step 5,
backups have to be set up on the server: they don't run until a recovery key is confirmed.

## Left to the builder

Twenty templates of today that publish ports of the server are looked at one by one in step 1.

The exact fourteen categories, how the list for searching is stored, and which apps are popular at first.
