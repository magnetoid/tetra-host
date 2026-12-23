# Project-first console, built from plugins

**Date:** 2026-12-15
**Status:** approved by the owner on 2026-12-15
**Where:** new app `apps/console`, plus small additions to the backend in `app/`

## Why

The owner wants a hosting panel as advanced as Vercel, and finds today's Tetra Host console too
confusing to be that. The backend code stays. The front end and the way the panel is organised are
redone first.

What makes today's console (`apps/web`) confusing:

- Five levels to reach one app: platform, team, project, environment, service.
- 22 menu items over three menus, and the menu is swapped when you open an app.
- The same thing in several places: deployments are on Overview, on Activity and inside each app.
- An app has no Logs, Domains or Settings in its own menu.
- Owner tools (plans, teams, AI credits) sit in the same path as everyday work.

## What the owner decided

1. Reuse the Tetra Host code. Front end and panel organisation come first.
2. **Project first**, like Vercel: open a project and everything about it is in its tabs.
3. **The system is completely modular and works with plugins.**
4. The direction of the clickable mockup (`panel-v1.html`, shown 2026-12-15) is approved.

Everything else here is a proposal that the owner approves by approving this document.

## Goals

- Anything about a project is at most two clicks from the home page.
- The main menu never changes while you move around.
- The panel is assembled from what plugins declare. Switching a plugin off removes its screens.
- A person who has used Vercel can deploy, read a failed build and roll back without help.

## Not in this project

- Several servers, scaling, serverless functions or an edge network.
- Moving builds out of the panel process (roadmap phase 2).
- Plugins written by outside developers, a plugin store, or installing plugin code at runtime.
- New AI features. The owner wants those to come later through Janus.
- Reseller and customer levels, payments and invoices (roadmap phases 5 and 6).
- Moving any Plesk or Coolify site.
- Turning an imported or template app into one deployed from Git (see "Kinds of app").

## What would make it a failure

- Plugins adding menu items until the menu is as crowded as before.
- Two consoles to maintain for good. `apps/web` is removed at the end.
- Screens showing invented or guessed values. If the backend doesn't know it, the panel doesn't show it.
- Anyone seeing another team's data.

## Approaches considered

**How the panel is organised** (the owner picked the first)

| Approach | Good | Bad |
|---|---|---|
| **Project first, like Vercel** | Everything about a site in one place, short menu | Long Overview for projects with many services |
| Service map, like Railway | Great for complex apps | Too much for a simple website |
| By type, like Plesk | Familiar | One site's parts are scattered, which is today's problem |

**Where it is built** (proposal, shown to the owner without objection)

| Approach | Good | Bad |
|---|---|---|
| **New app `apps/console` beside `apps/web`** | Today's console keeps working; clean start; good parts are copied over | Two front ends for a while |
| Rework `apps/web` in place | One front end | Live console is half old and half new for weeks |
| Separate repository | Full separation | API changes and screens drift apart |

## How the panel is organised

### Words

- **Team**: the account. Members, plan and plugins belong to it.
- **Project**: one site or product, with everything it needs.
- **Environment**: Production, Staging or a preview. A switch inside the project, not a level.
- **Service**: one running part of a project: an app or a database.
- **Deployment**: one attempt to put a new version live. It belongs to an app.

### Main menu

`Projects`, `Domains`, `Activity`, `Usage`, `Settings`. Always in this order and the same on every
screen. `Domains` and `Usage` come from plugins. At the bottom, for platform admins only:
**Platform admin**. The team name and the account menu ("Your profile" with name, email,
photo, password, two-step sign-in and API keys; light or dark; sign out) are in the top right corner of every page.

### Project screens

A header with the project name, the environment switch, **Visit site** and **Deploy**. Below it, tabs
in this order: `Overview`, `Deployments`, `Activity`, `Analytics`, `Domains`, `Variables`, `Settings`.

**Projects with several apps.** Deployments, the app log under Activity, Variables and the Build settings belong to one
app. When an environment has one app, it is used silently. With more, those tabs show an app picker,
and the choice follows you from tab to tab. Overview, Visit site and Deploy use the *main app*: the
first app created in that environment, changeable in project settings. With no app at all (only a
database), those tabs show how to add one, and Visit site and Deploy are hidden.

**Kinds of app.** Not every app came from Git, and the panel must not treat them alike. A Git deploy
writes a new one-container setup without volumes and removes the other containers, so running it on
an app imported from Coolify or installed from a template would cut the app off from its data.

| | From Git | Imported or template |
|---|---|---|
| Overview, Activity, Analytics, Domains | Yes | Yes |
| Start, stop, restart | Yes | Yes |
| Deploy, Build, Git, Health check, rollback | Yes | Hidden, with a line saying how the app was added |
| Variables | Yes | Hidden. They live with the import or template and can't be edited yet |
| 30-day band | Yes | One block since it was added |

The backend refuses too: deploy, redeploy, push hooks and rollback answer 409 for these apps,
whichever way they are called. Converting one to Git, keeping its data, is a project of its own.

**Environment switch.** Lists Production, other environments, then previews by branch name. A preview
belongs to its app, even though the backend stores it as its own stack. Variables are read-only in a
preview because it inherits them from its app.

### Where today's pages go

| Today | New place |
|---|---|
| Overview (dashboard) | Removed. Projects is the home page. Provider status goes to Platform admin |
| Projects, environments | Projects, and the environment switch |
| App: deployments, previews | Project, Deployments and the environment switch |
| App: compute, metrics, errors | Project: Overview (running state), Analytics |
| App: variables | Project, Variables |
| Logs | Project, Activity |
| Databases, database page | Project, Overview, then the database's own page under the project |
| Deploy hooks | Project settings, Git |
| Jobs | Project settings, Cron jobs |
| Uptime monitors | Project: Analytics for results, Settings, Alerts for setup |
| Domains, DNS, Mail | Domains, with DNS, Web and Mail tabs on each domain |
| Activity (deploys) | Activity |
| Members, SSO | Settings, Members |
| Templates (`/apps`) | "+ New" |
| Storage, AI | "+ New" to create, Settings to manage |
| Marketplace (Cloudflare and AI add-ons) | Settings, Add-ons |
| Usage | Usage |
| Account | Account menu |
| Super admin, teams, plans, credits, admins, audit | Platform admin, with its own side menu |
| Sign in, register, invite, docs, status | Same addresses as today |

### Addresses

`/projects`, `/projects/{project}/{tab}?env={environment}&app={service}`,
`/projects/{project}/databases/{id}`, `/domains/{name}/{tab}`, `/activity`, `/usage`,
`/settings/{section}`, `/admin/{section}`. Production is the default and isn't written in the address.
Old addresses such as `/apps/{stack}/deployments` redirect to the new place.

## How plugins work

### The rule

The core knows no feature by name. A plugin says what it adds, and the panel is built from the answer
of one endpoint. Built-in plugins use exactly the same system as any later plugin.

| Core, can't be switched off | Plugins |
|---|---|
| Sign-in, account, teams, permissions | Domains and DNS, Mail |
| Projects, environments, apps | Databases, File storage |
| Deployments, logs, variables | Analytics, Uptime, Errors |
| Activity, Settings, plugin manager | Cron jobs, Templates, AI models, Usage and billing, Add-ons, Importers |

### What a plugin declares

`PluginMeta` in `app/plugins.py` grows into the manifest planned in the roadmap. This project adds
only what the panel needs: `key`, `version`, `label`, `description`, `requires` (other plugins),
`audience` (team or platform admin), `core` (yes or no) and `contributes`, which lists items for these
fixed places:

| Place | Example |
|---|---|
| `menu` | Domains |
| `project_tabs` | Analytics |
| `overview_cards` | Uptime |
| `project_settings` | Backups |
| `domain_tabs` | DNS |
| `team_settings` | Add-ons |
| `admin_sections` | Plans |
| `new_items` | Database |

Each item has a stable `id`, a `label`, an `order` and, where it makes sense, the role it needs.
There is no other way for a plugin to add to the panel. Search (⌘K) is built from the same lists, plus
projects, services and domains.

**Menu items are restricted.** Only plugins on an allow list in the core may use `menu`, today Domains
and Usage. A test fails if any other plugin tries.

### How the front end uses it

Each plugin has a folder, `apps/console/src/plugins/{key}/`, which maps item ids to screens. The shell
reads the declared list from the backend and looks up the matching screen. An id with no screen is
left out and reported in the console log, and a test checks that every declared id has one. No
screen outside a plugin's folder may import from it. A lint rule enforces this.

### Switching on and off

- **Platform level:** the platform admin decides which plugins exist. A plugin that is off here is
  invisible to everyone.
- **Team level:** the team's owner or an admin switches the available ones on or off in Settings,
  Plugins. Other members can look but not change.
- Stored in a `plugin_state` table: plugin key, team (empty for the platform level), on or off, who
  changed it and when. No row means on, so nothing disappears when this ships. `PLUGINS_DISABLED` in
  the server settings switches one off without the panel.
- **When off:** its items leave the panel and its endpoints answer 404 with `plugin_disabled`, for the
  console, the command line tool and MCP alike.
- **What keeps running:** data is kept, and anything already running for visitors keeps running.
  Databases, domains, mailboxes and their backups go on. Scheduled work that the plugin itself does
  (cron jobs, uptime checks and their alerts) pauses, and the switch says so before you confirm.
- **Endpoints an app uses while serving visitors** aren't blocked by the switch. Today that is only the
  AI chat endpoint. Switching AI models off hides its screens and stops new keys, existing keys keep
  working and costing money, and the switch says so and links to the keys.
- **Dependencies:** Mail needs Domains. Switching Domains off asks to switch Mail off too.
- Every change is written to the audit log.

This goes one step beyond the roadmap, which planned only the platform level for now. The team level
is what "modular" means to the people using the panel.

### New endpoints

- `GET /meta/capabilities`: for the signed-in person and team, the plugins that are on and their
  items, already filtered by role.
- `GET /plugins`, `PUT /plugins/{key}`: list and switch, for a team.
- `GET /admin/plugins`, `PUT /admin/plugins/{key}`: the same for the platform.

The `/api/v1` routes of a plugin get a `require_plugin(key)` guard, and so do the other ways in: the
DNS and mail fields in `/graphql`, and the old server-rendered `/mail` and `/dns` pages. The routes stay in `app/api/routes.py`
for now. Splitting that file is roadmap phase 1 and not needed here.

## Screens

The mockup is the reference for layout and tone. All names below are what people see.

**Projects.** One row per project: state, name, address, a band of the last 30 days, and the last
change. In the band each block is a version and its width is how long it was live. Blue is live now,
red is a failed deployment. Find box and "+ New".

**Overview.** Address, version, branch, commit, who deployed it, how long it took. The 30-day band,
where choosing a block offers a rollback if its image is still kept (the 5 newest by default). For an
older one it offers to build that commit again. Services. Cards from plugins. On a preview, a banner says
visitors don't see it, with **Make it live**.

**Deployments.** List on the left, one deployment on the right: four steps (get code, build, health
check, go live), the log as it happens, and for a failure the reason in plain words first. Actions:
cancel, try again, roll back.

**Activity** (since 2026-12-23; before that, Logs and the menu's Activity were apart). Two views, each with
its own address: **App log** and **Changes**, what people changed in this project. The menu's Activity has
the same two for the whole team, and asks for a project before it shows a log.

**App log.** The newest output of the chosen app, refreshed every few seconds, with search, an errors
filter and pause.

**Analytics.** Visitors, top pages, where visitors come from, uptime, errors, and memory and processor
use right now. Each part appears only if its plugin is on. Page speed is left out because nothing
measures it, and so is a memory history. Uptime history starts the day this ships, and the screen says
since when it has been counting.

**Domains tab.** The project's addresses and their state, with the DNS record to add while one is
waiting.

**Variables.** List, add, edit, delete, paste many at once. Secret values are never shown again.
References to other services are picked from a list. A note says changes apply at the next deployment.

**Project settings.** General, Git, Build, Health check, then sections from plugins. General also has
**Move a service** to another project or environment. It first lists the variables that refer to that
service or from it, because such references only work inside one environment, and refuses until they
are changed.

**Delete project.** Works only on an empty project, as the backend does today. If something is left,
the screen lists it with a link to each part. Nothing is deleted in bulk, because deleting a database
also deletes its backups.

**Activity.** Deployments, settings changes and sign-ins for the team, newest first.

**"+ New".** Project from Git, plus what plugins add. From inside a project, new services go into that
project and environment. From the home page you choose a project or make a new one.

### Look and behaviour

- Colours, Geist type and light or dark from today's `globals.css`. Light is the default. Blue is used
  for what is live and for the main action, green, amber and red only for states.
- No decoration: no all-capital labels, no gradient, no card around everything.
- Works from 375 px wide, by keyboard, with visible focus and with reduced motion. WCAG AA contrast.
- Every list has an empty state that says what to do next. If one source fails, the rest of the page
  still shows and the failed part says so.
- Deleting a project, a database or a domain asks you to type its name.
- Words are plain: "Roll back to this version", not "Promote artifact".

## What the backend must add

Checked in the code on 2026-12-15. Without these, parts of the mockup can't show true data.

| Needed for | Missing today | Change |
|---|---|---|
| The 30-day band | `GET /deploys` only ever returns the team's 20 newest | Add project, environment and date filters, and let `limit` work |
| Version names, who deployed | Only the commit id is stored | Store the commit message, its author and who or what started it |
| How long it took, the four steps | Only a status and a text log | Store the start, end and result of each step |
| The band's blocks | No record of when a version stopped being live | Work it out from the next successful deployment of the same app |
| Rollbacks in the list | Look like a normal deployment | Store the kind: deployment, rollback or made live from a preview |
| Health check | None. A container that starts counts as live | Save a path and time limit for each app, and check before finishing |
| Build settings | None | Save folder, build command and start command for each app |
| Make it live | None | Deploy the preview's commit to its app as a new build, because settings and variables can differ |
| Cron jobs and uptime in a project | Both belong only to the team | Add an optional project link. Unlinked ones are listed in team Settings |
| Activity | The audit log has no team, and it skips sign-ins, deployments, variables, domains, DNS, mail and member changes | Add the team, and record those events, never with secret values. Older entries stay visible to platform admins only |
| Main app | None | Save it on the environment |
| Deploy and Try again | An existing app can only be redeployed by a push from GitHub | Add a redeploy endpoint |
| Building one exact commit | The builder can only fetch the tip of a branch or tag | Let it fetch a commit |
| Uptime history | Only the latest check is kept | Store changes between up and down, for 90 days |
| Kinds of app | Any app can be redeployed as if it came from Git | Refuse it for imported and template apps |
| Previews in the right project | A preview is filed under a project named after its app, not the app's own project | Follow the app's project |
| Removed apps staying gone | A removed Git app returns to the list because its deployments remain | Remove them from the index, keep the history out of sight |

**Old deployments** have no message, author or steps. They show the short commit id and only what is
known.

**Health check, first version.** The new container is started next to the old one and checked on the
private network. Only when it answers does it replace the old one. If it doesn't, the old version
stays and the deployment is marked failed. An app with no path set is checked by whether its port
accepts a connection. This covers apps from Git, which have no volumes. Imported and template apps
aren't deployed this way.

**Parity.** The project rule stands: what the dashboard can do, the `tetra` command line tool can do,
and MCP where it is safe. Plugin switches, build settings and health checks get commands. MCP may
list plugins but not switch them.

New columns and tables go in Alembic migrations. Every new query is limited to the team and has a test
that proves another team gets a 404.

**Sorting existing services.** Today every app that was never placed gets a project of its own, and
unplaced databases share one project called "Databases". Nothing is moved automatically, because a
wrong guess could break variables. Before the switch-over the owner sorts them with Move a service,
helped by a list of suggestions based on which app already refers to which database.

## How it's built

- `apps/console`: Next.js 16, React 19, Tailwind 4 and shadcn/ui, the same as `apps/web`. Code worth
  keeping is copied over and tidied: the API client, sign-in, types, log stream, charts, DNS, mail and
  database forms. Nothing is imported from `apps/web`, so it can be deleted.
- The panel calls `/api/v1` only, through the same proxy and session cookie as today.
- Sample data lives behind the same API client, switched on with `TETRA_SAMPLE_DATA=1` in development
  only. A production build refuses to start with it on.
- Tests: the manifest and switches, team isolation, every plugin id having a screen, the main flows in
  a real browser, and an accessibility check on each main screen.

## Order of work

Each stage is its own plan and pull request, and ends with something the owner can look at.

1. **Shell and the five mockup screens** in `apps/console` with sample data, built from a sample
   plugin list. The owner clicks through it before anything is connected.
2. **Plugins in the backend:** manifest, switches, `/meta/capabilities`, guards, commands. The shell
   and plugin manager run on real data.
3. **Projects, Overview, Deployments, Logs, Variables, Settings** on real data, with the backend
   additions for deployments, build settings and health checks. The refusal for imported and template
   apps comes first, as its own small fix.
4. **The remaining plugins:** Domains, DNS, Mail, Databases, Analytics, Uptime, Errors, Cron jobs,
   Templates, Storage, AI, Usage, Add-ons, plus Activity and Platform admin.
5. **Switch over:** the new console runs on a second address beside the old one, then takes over
   `console.cloud-industry.com` when the owner says so. The old one stays ready for 14 days as a way
   back, then `apps/web` is deleted.

Nothing is put on the production server without the owner's go-ahead.

## Done when

- Every page in the "Where today's pages go" table works in its new place on real data.
- Switching each plugin off and on again removes and restores its screens and loses nothing.
- A deliberately broken version of a test app never reaches visitors.
- All checks are green: `pytest`, `ruff check .`, and the console's lint, types and tests.

## Calls made while writing this

Not discussed with the owner, so worth a look while reading:

- Imported and template apps get fewer screens instead of being converted to Git.
- A project must be empty before it can be deleted.
- Services are sorted into projects by hand, with suggestions.
- No page speed or memory history for now. Uptime history starts when this ships.
- Teams can switch plugins too, not only the platform admin.
- The old console stays available for 14 days after the switch.
- Platform admin (stage 4f): Admins is a list to read, because platform admins are set up on the server. There is no
  "New team" and no moving a team to another plan. Pricing rules stay in the CLI. Plans and AI credits belong to the
  Usage plugin and go when it is off for everyone. A rejected team can't be brought back in the
  console; the server's own `/admin` page still can.
- Before the switch-over: a team that isn't active sees why instead of the panel. The public status page doesn't give
  the reasons for a problem. The classic dashboard's AI playground, where a model could be tried, has no place here.

## Left to the builder

File layout inside `apps/console`, component names, exact endpoint payloads, icon choice, spacing,
the test tools, and how the charts are drawn.
