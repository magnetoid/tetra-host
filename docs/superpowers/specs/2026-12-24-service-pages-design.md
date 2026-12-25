# Every service of a project has its own page

Status: approved by the owner on 2026-12-24.

## Why

A project can hold several apps and databases already, but the console hides it. Deployments, Variables and
Settings are tabs of the project that show one app at a time, so a project looks like one deployment. The
owner wants it to work as people know it from Coolify: open a project, see everything in it, open one thing
and find all that belongs to it. The example that started this: a website and a Supabase in one project, each
deployed on its own.

**It works when** somebody who opens a project sees how many services it has and how each is doing, adds
another without help, and never has to wonder which app a setting is about.

## Goals

1. A project's first page lists its services. Each app has a page with its own tabs.
2. "+ New service" in the project adds an app from Git, an app from a template, or a database.
3. Templates that bring files can be installed, Supabase among them.
4. An app from a template can be looked after: its addresses, passwords and variables can be seen and changed.
5. The same in the CLI and for AI apps, as far as each may go today.

## Not in this design

- DNS, Mail, Storage and Security stay tabs of the project. They belong to it, not to one app.
- A map of services with lines between them.
- Pasting a compose file of one's own. The rules for templates would hold for it, but it needs its own look at safety.
- Listing or deploying anything in Coolify. It stays a source of imports only.
- Cutting one running stack in two, such as a website that was imported together with its Supabase. That moves
  live data, so it gets a plan of its own and the owner's yes for each app. Steps 1 and 2 are what it needs first.

## Approaches

| | For | Against |
|---|---|---|
| **A page for each service** (chosen) | What belongs to an app is in one place. The page of a database works this way already | One more click in a project with a single app |
| A better app picker on today's tabs | Small change | The project still looks like one deployment |
| Every app a project of its own, in a group | No change to the tabs | Shared variables, DNS and mail would be split |

## What people see

### The project

```
Shop                    Production v          Visit site   + New service
Overview   Activity   Analytics   DNS   Mail   Storage   Security   Settings

Services
  ● website     From Git         shop.example          Live since 24 Dec     ...
  ● supabase    From a template  api.shop.example      Running               ...
  ○ worker      From Git                               Stopped               ...
  ● main-db     Postgres 17                            Running               ...
DNS ...   Mail ...   Storage ...
Cards: visitors, uptime, latest log lines
```

- **Deployments, Domains and Variables leave the project's tabs** and go to each app. The project's Overview
  keeps the list of services, which plugins add to as today, and the cards. What is live, the last 30 days
  and "Deploying now" move to the app's Overview; the row of an app in the list says when it is deploying.
- **Visit site** opens the main app, as today. **Deploy** is on the app's page, and in the menu of its row.
- **Analytics** and **Activity** stay for the whole project. Analytics keeps its app picker. Activity loses
  the app log, which moves to the app, and keeps the list of changes.
- A project with one app looks the same as any other. Two layouts that switch when a second app is added
  would be harder to learn than one more click.

### An app

```
Shop / supabase         ● Running      Visit site   Restart   ...
Overview   Deployments   Logs   Domains   Variables   Settings
```

| Tab | What is there | Which apps |
|---|---|---|
| Overview | What is live, the last 30 days, the parts the app is made of with the state of each, its errors | All |
| Deployments | The list, the build log, rollback | From Git |
| Logs | The app's log, with a choice of the part | All |
| Domains | Its own addresses | All |
| Variables | Its variables and references to other services | From Git and templates. For imports, and templates without a recipe (below), it says why nothing can be changed |
| Settings | Git, Build, Health check, Volumes, Backups, Remove | Git, Build and Health check only for apps from Git |

- A tab that makes no sense for an app isn't shown. An old link to it says how the app was added, as today.
- The way back is the project's name in front of the app's. The environment switch leads to that
  environment's Overview, because an app has another name in each.
- A preview's app has the same page. Its variables stay read-only.
- A database keeps the page it has.
- **The project's Settings** keep what is the environment's or the project's: General (name, main app,
  environments, delete), the daily backup plan, the schedule of database backups, Uptime and Cron jobs. An app's
  Backups show only what that app has, with "Back up now" for the environment as today, history and restore.

### Adding a service

"+ New service" is in the project's header, in an empty project, and nowhere asks for the project again. It
offers what `new_items` offers today, without what isn't a service (a domain, a mailbox). The "+ New" outside
projects stays as it is.

## How it is built

### Step 1: the pages

- **Addresses**: `/projects/{project}/apps/{app}/{tab}` and `/projects/{project}/apps/{app}/settings/{section}`,
  with `?env=` as today. `/projects/{project}/apps/{app}` opens Overview. Databases keep
  `/projects/{project}/databases/{id}`.
- **Old addresses go on working**: `/projects/{project}/{deployments|variables|domains}` and the app sections of
  `/settings/` lead to the same place of the app in `?app=`, or of the main app, and keep `?env=`, `?id=` and `?view=`.
- **Manifests**: two new places, `app_tabs` and `app_settings`. The core, `domains` and `backups` move their
  items there from `project_tabs` and `project_settings`. `for_git_apps` holds for both. Backups has an item in both
  settings. `errors` moves its card with a new place `app_cards`. As now, the console knows no plugin by name.
- **Endpoints**: most project endpoints take `?env=` and `?app=` already, so they stay. The errors card knows only
  the main app and learns `?app=`. New: the parts of an app
  (name, image, state) with the app's detail. A service in the project's answer also says whether it is
  deploying and since when it is live, so that the list needs one request. Both backends change together: the
  real one and `src/sample/backend.ts`.
- **CLI**: `tetra project show SLUG` lists all services already. New: `tetra project service SLUG NAME` says what
  the app's Overview says. The agents' tools get the same one, which only looks.
- The classic dashboard doesn't change.

### Step 2: templates that can be looked after, and that bring files

**What was installed is kept.** Today a template's passwords are made once, given to Docker and forgotten by the
panel, so nobody can look them up or change anything later. A new table, `app_recipes`, holds for each installed
template: the template's name, the compose file as it was installed, and its values, encrypted like variables.
With it, Variables shows every variable that the compose file mentions:

- **Made values** (passwords, keys, user names) can be seen, not changed. Many are used only at the first start,
  and a new one would cut the app off from its own data. A variable that sets up a database in the app is treated the same.
- **All others**, such as the mail server or whether people may sign up, show their default and can be changed. No new
  names, because the compose file wouldn't pass them on. Those named like a password, secret, key or token are secret.
- "Apply changes" starts the same compose file with the new values. Volumes stay. If it doesn't start, the panel
  starts it with the old values and says so. It can't undo what the app wrote to its data meanwhile.
- Only owners and admins see secret values, and each look is written in the audit log. AI apps never get them.
- Apps installed before this have no recipe, and their Variables say so. Nothing is guessed from running containers.

**The address an app knows itself by.** A template is told its address once, when it is installed. Variables gets
one choice, "The app's own address", from the addresses it has. Adding a domain changes nothing by itself: the
Domains tab offers "Use this address in the app too", which is an "Apply changes".

**Removing an app and keeping its data.** Its name stays the team's as long as the data is there, on every way an
app or database is made. Keeping the name, the row on Overview and "Delete the data" need no recipe and go first, on
their own. "Install again" comes with recipes; until then the row says that the panel can't put the app back yet.

- The project's Overview lists it as "Removed, its data is kept", with "Install again" and "Delete the data".
- "Install again" asks first, then uses the same recipe, so the passwords fit the data. Nothing else can be
  made under that name until the data is deleted.

**Files.** 28 of the 354 templates are refused only or first because they bring files of their own. For 26 of them
that is the only reason.

- The panel writes them into the app's own folder, `data/stacks/{app}/files/`, where the importer puts
  files already, and mounts each of them read-only.
- The names on the server are made by the panel, never taken from the template. The content is written as it
  is, up to 1 MB for each file.
- `compose_guard` stays as strict: the panel first takes the files out, then the guard checks what is left, and
  only then are the panel's own mounts added. A template still can't mount a folder of the server.
- **A list of those that were tried.** Each of the 26 is offered only after it was started with a real Docker on
  GitHub and answered. Some must be able to change their file, which doesn't work read-only; those stay refused, with
  the reason. The list grows one by one, and the first release needs only Supabase and five others.
- Removing the app removes its folder, unless its data is kept.

**Supabase.** The catalog's version can't be used even then: a log collector in it wants control over Docker,
and with it over every app on the server. That stays refused. The panel gets a version of its own, kept beside
the catalog so that an update of the catalog doesn't overwrite it:

- Kept: the database, sign-in, REST, realtime, file storage with its image resizing, edge functions, Studio with the
  service it reads the database through, and the gateway in front.
- Left out: the log collector and the analytics service that only it feeds (the logs are on the app's Logs tab), the
  second storage server (files go to a volume), and the connection pooler. So other apps use the API, and nothing
  outside the app reaches the database directly.
- One address. The API and Studio are both behind it, and Studio asks for the made name and password.
- The panel learns to make the two keys that Supabase apps use (anon and service role), which are signed with
  the app's own secret. Today they would come out empty.
- **Signing up** needs a mail server, because Supabase confirms each address by email. That stays on. Until SMTP is
  filled in under Variables, Overview says that only people added in Studio can sign in.
- After installing, Overview shows the address, the anon key and where the service key is.
- Another app in the same environment can refer to it in Variables: `${{supabase.url}}`, `${{supabase.anon_key}}` and
  `${{supabase.service_key}}`. References know only databases today, so a template learns to say which fields it offers.
- **Memory**: our version says how much it needs in all and how that is shared between its parts, and the parts are
  held to it. When a team's plan gives an app less, installing is refused before anything starts, and says so.
- **Backups**: a restore must work, not only a backup. Supabase has roles and extensions of its own, so its database may
  need its own scripts for both. Until that is proved, its Backups say that it can't be restored from the panel.

## Safety

- Every endpoint finds the app through the team, the project and the environment, as today. An app of another
  team or project answers 404 on its own page too.
- Nothing about a running app changes when step 1 is deployed. Step 2 adds a table and changes no app that
  is installed.
- "Apply changes" and a restore of the same app wait for each other, like deployments do (`app_turns`).

## How it is checked

- Each new place in the manifests, every old address, and every tab for the three ways an app can come (Git,
  template, import), for a preview, and for a member who may only look.
- In the browser with the real backend: a project with two apps and a database, adding the third service, and
  all of it with the keyboard, on a phone's width and in dark.
- With a real Docker on GitHub: a template with files is installed, changed and removed. Supabase is installed, a
  person who was added signs in, a row and a file are saved and read back, both are there after "Apply changes", and
  both come back from a backup after they were deleted.
- Whoever builds step 2 first proves the Supabase version there, before the screens are built on it.
- A name with kept data is refused to another team, for templates, Git, databases, imports and previews.

## Order

1. **Names with kept data** stay the team's, and the data can be deleted. Small, and first.
2. **The pages** (step 1). Useful alone, and everything else is shown on them.
3. **Recipes and files**, then **Supabase** (step 2).

Each is a pull request of its own, merged and deployed only with the owner's yes. The approved work on mailboxes
touches the Mail tab only, so the two don't get in each other's way.

## Left to the builder

The exact wording on screen, how the parts of an app are drawn, and the shape of the new answers, as long as they
follow what the console does today.
