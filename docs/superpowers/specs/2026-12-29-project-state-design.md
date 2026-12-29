# The project page says how the project is

Status: on 29 December 2026 the owner said to go on with all the changes. Merging and deploying are asked for apart.

The first of four packages that make the project page complete. The order comes from research of 29 December 2026.

## Why

The project page shows what a project is made of, not how it is. After a failed deployment the list, which opens
first, still says "Live since" with a green dot, while the map says "Build failed". A database that keeps crashing
has a grey dot in the list and on the map, and is "Stopped" on its own page. An app of several parts says "Stopped"
although it works, when one part did its job and ended. An app from Git can't be restarted in the panel. What each
app uses is measured, but shown only on the team's Usage page.

**It works when** somebody who opens the panel sees within five seconds which project has a problem, what it is and
whether the site still runs, and when nobody has to leave the project to restart an app or see what it uses.

## Goals

1. One failure is told in the same words everywhere: Projects, the list, the map, the service's page, a team's page in
   Platform admin, the CLI, AI apps.
2. A line under the project's name says on every tab how the project is.
3. Every app that was ever live can be restarted, except previews, and each button says what it does.
4. Changed variables say that they wait, with a button that applies them.
5. What each service uses is on the project's Overview and on the app's.

## Approaches

| | For | Against |
|---|---|---|
| **The server decides how a service is, once** (chosen) | One rule for every screen, the CLI and AI apps | Every project page asks the database one question more |
| The list also reads what the map reads | Smallest change | Projects, the CLI and the database's page would still say something else |
| Start with the whole "Needs attention" list | Most useful in the end | Needs these states first, or it would repeat today's wrong ones |

And for changed variables:

| | For | Against |
|---|---|---|
| **Build the version that is live again** (chosen) | The way exists and is tested, also in the CLI. Right for variables that a build uses too | A build, so minutes and not seconds |
| Start the image that is there with new variables | Seconds | Wrong for variables that a build uses, a new kind of deployment, and several ways to say something untrue |

## What people see

```
Shop    Production v                                           Visit site   + New service
● Live. "New checkout", since 24 Dec by Ana.   2 problems
Overview   Activity   Analytics   DNS   Mail   Storage   Security   Settings

Services                                                                      List | Map
Apps
  ● website    App from Git, shop.example      Live since 24 Dec                      ...
  ● worker     App from Git                    Build failed 29 Dec, 14:05             ...
                                               The version from 20 Dec still runs
  ● supabase   App from a template             Running                                ...
Databases
  ● main-db    Postgres 17                     Keeps crashing                         ...

What it uses, last 24 hours                                           See all use
             Memory    Most at once   Processor   Disk      Traffic
  website    310 MB    420 MB         0.2 CPU     1.4 GB    2.1 GB
  main-db    190 MB    210 MB         0.1 CPU     3.0 GB    -
```

### How a service is

The first line that fits counts.

| What happened | Dot | Words |
|---|---|---|
| A backup is being restored into it | Blue, moving | Being restored |
| A new version is on its way, or a database is being made | Blue, moving | Deploying now, or Starting |
| Nothing of it runs, and Docker starts it again and again | Red | Keeps crashing |
| It is paused, and no backup of it is running | Red | Stands still since its backup |
| The newest deployment failed, an older version runs | Red | Build failed 29 Dec, 14:05. The version from 20 Dec still runs |
| The newest deployment failed after it took over, and there was none to go back to | Red | Didn't answer after it went live 29 Dec, 14:05 |
| The newest deployment failed, nothing was ever live | Red | Build failed 29 Dec, 14:05. Nothing is live yet |
| It runs, but one of its parts doesn't | Red | *part* keeps crashing, or *part* stopped with an error |
| It runs | Green | Live since 24 Dec, or Running |
| Nothing was ever live, and nothing failed | Grey | Nothing is live yet |
| Nothing of it runs | Grey | Stopped |
| Docker didn't answer | Grey | Can't be checked now |

- **While a backup pauses an app for a moment**, it counts as running.
- **A failure isn't lost** when the app is stopped or crashes, or Docker is silent: "Stopped. Build failed 29 Dec, 14:05", with a
  red dot. It ends when a later deployment or rollback succeeds. A cancelled one doesn't end it: Projects works this way, the
  map doesn't yet.
- The words for a failure are the map's: "Couldn't get the code", "Build failed", "Didn't start", "Couldn't go live",
  and "Deployment failed" when nobody knows which step it was. New: "Rollback failed", "A variable couldn't be filled in"
  and "Interrupted by a restart of the panel", which are called something else today.
- They lead to that deployment. "Keeps crashing" and a part lead to the app's log, or to the database's page.
- **Parts.** One that ended without an error is "Finished" and doesn't count. An app whose parts all ended is stopped.
- "The version from 20 Dec" is the day it was deployed, with the time when that is the day of the failure too.
- Times are in UTC, as everywhere in the console.

### The line under the name

- It is about the environment that is open and its **main app**, because that is what visitors see. With more than one app
  it names it: "website is live". Outside production it says "Runs", because visitors don't see it.
- After it come the live version and who deployed it, for an app from Git, with a link. Then the problems of all services: one is
  told ("worker: build failed") and leads to its place, more are counted ("2 problems") and lead to the list.
- While a new version is on its way: "Live. A new version is on its way", or "Deploying the first version".
- Without an app: "No app here yet", and then the problems of the databases, if there are any.
- **A problem of another service doesn't make the project red.** The dot is the main app's; the problems are red words.
- It never says that the site opens. Nothing checks that from outside unless somebody made a check, so that comes with
  the second package.

### Projects

Each row's dot follows the same rule. Under "Last change" are the problems of all services in production, in the same
words and however old, so a second app that fails or a database that crashes is seen without opening the project. A platform
admin sees the same words on a team's page, without links.

### What can be done with an app

| In the menu | Says | For |
|---|---|---|
| Deploy | Builds the newest code | Git |
| Restart | The same version with the variables it has. Takes a few seconds | All that were ever live and aren't stopped, also one that keeps crashing, stands still or can't be checked now |
| Stop | Asks first | The same as Restart |
| Start | The same version with the variables it had | All that are stopped, or can't be checked now |

- **Stop asks**: "Stop website? Nobody can open it until it is started again." For Git it adds "The next deployment
  or rollback starts it too", for a database "Apps that use it stop working".
- The app's page shows one button beside the menu: Deploy for Git, Restart for the rest.
- **From the moment a deployment waits until it has ended**, Start, Stop and Restart are off, and the menu says why. While it
  can still be cancelled, which is until its image is built, the menu says that too and leads to it. The CLI and AI apps get
  the same answer.
- An app that was never live has only Deploy and Remove. A preview has only Deploy, as today.
- Who may: Deploy everybody in the team, the rest owners and admins, as today. Members get a menu with Deploy in the
  list and on the map too, where they have none now.

### Variables that wait

- When what the live version got differs from what is saved, the Variables tab says "Your changes wait. The app gets them
  with its next deployment, not with a restart." with the button **Apply changes**. The app's Overview says it too.
- Apply changes builds the commit that is live again, with the newest variables. It never brings newer code: when that commit
  isn't known, or the app's repository was changed since, the button isn't there and the tab says that only Deploy brings the
  changes. Like any deployment it also takes what else was saved since, such as a build command or a volume. It is tried first,
  and when it fails there, the version that runs stays. An app that keeps files is checked once more after the change, and when it
  fails then, the old version is put back if there is one.
- A change that was taken back doesn't wait. A new password of a database that a variable refers to does.
- When nobody knows, nothing is claimed. For a version from before this was installed the button is there. When a variable can't
  be read or filled in, there is no button: the tab names the variables to enter again, and a deployment that is started anyway
  fails before it builds and says the same. Today it goes on with empty values.
- A preview shows its app's variables, and says "The preview gets changes with its next deployment".

### What it uses

- A card on the project's Overview with one row for each service in the list, and a card on the app's Overview. In every
  environment except previews, also without an app. Last 24 hours: memory on average and at most, processor, disk,
  traffic. What isn't known is a dash, never 0.
- Both belong to the Usage plugin and go when it is off. The card leads to Usage, and Usage leads to the project.

### Small things

- With more than one app, the Visitors and log cards say which app they are about. Visitors leads to Analytics.
- "Add one in the project's settings" (Uptime) and "the time set in the project's settings" (a database's backups) are links.
- A mail domain on Overview opens the project's Mail tab at that domain, not another page.
- "Couldn't be checked" at a mail record is yellow, not red like a missing one.
- Beside the project's name is a menu of the other projects, and beside the app's name one of the project's other services.

## How it is built

- **One place decides**: `app/modules/console/state.py` turns Docker's words, the parts, the newest deployment, a restore
  and a backup into `state`, what it is `busy` with (being restored, starting or deploying) and a `problem` (`what`, `at`, `deployment`, the
  version that still runs). `ServiceOut` gets `busy` and `problem`. The project's summary gets the same two for its main app, and
  `problems` of all services with their names. `everRan`, `liveSince` and `crashing` stay, and `crashing` is only true when nothing
  of the app runs. The map's `problems` are filled from the same place, because a `tetra` on somebody's computer reads them.
  `state` gets no new values.
- **Parts**: `docker compose ls` says "exited(1), running(9)", where the numbers count containers. Which one it is and how it
  ended is asked once for the whole server, and only when a listed app has such a mix. Without an answer in time the
  app counts as running.
- **Buttons** use the endpoints that exist (`/apps/{app}/{action}`). New there: the refusal above. And before any version takes
  over, with volumes or without, a button that is still working is waited for.
- **Apply changes** is `deploy_again` with the live version's commit, which the console, `tetra deploys redeploy --commit` and the
  AI tool `redeploy_app` already have.
- **When a new version fails after it took over**, the old one gets back the variables it had, read from its own container before
  that is replaced. Today it gets the new ones, which may be what broke the new version. This is only for apps that keep files. If
  the panel restarted in between and that container is gone, they are lost: the old version then gets the newest ones, as today, and
  the deployment's log says so.
- **Waiting variables**: a new column on `deployments` keeps two keyed hashes (made with the panel's own secret): of what
  the app got and of what the build got, references filled in. They are made from the app's variables as the container gets them, without what
  the image brings itself, also when a deployment goes on after a restart of the panel or its version stays up although it failed.
  A version that is put back with its old variables keeps the hashes it has. If it had to get the newest ones, they are made again.
  A rollback takes the build's from the version it starts. Compared, they say whether something differs, never what it was.
- **What it uses**: `/console/projects/{slug}/cards/usage?env=&app=` from the Usage plugin, out of what `measured_use` knows.
  It is drawn apart from the other cards, which are only for production.
- **The menu of projects** reads the list only when it is opened.
- **CLI and AI apps**: `tetra project show`, `service` and `map` say the same states and problems. `tetra deploys env list` and
  the tools for variables say whether changes wait, and how to apply them without newer code.
- `apps/console/src/sample` answers the same, with a service for each row of the table above.

## Safety

- Every question goes through the team, the project and the environment, as today. What was asked for the whole server is
  used only for the team's own apps.
- Nothing changes for a running app when this is deployed. The migration adds one column that may be empty.
- When Docker is slow or silent, the page opens as today and says "Can't be checked now".
- The variables of the old version are held only in memory, while it is being replaced. They are never logged.

## How it is checked

- A test for each row of the table, on every surface: Projects, details, map, a team's page, CLI. The same words come from
  one place.
- Parts: finished, ended with an error, crashing, all ended. A backup and a restore in progress. Docker silent.
- Buttons: for each state of the table; while a deployment waits, builds and takes over; a Stop pressed just before a version takes over; an app that was
  never live; a preview; a member; another team's app.
- Variables: set, deleted, taken back, a reference that changed, one for the build, a rollback, a version from before,
  another panel secret, a changed repository, and a new version of an app with a volume that fails after it took over, also with a
  restart of the panel in between.
- In the browser with sample data: list, map, Projects and the app's page, wide and on a phone, dark, by keyboard.
- With a real Docker on GitHub: an app with a helper that ends, a restart that keeps the old variable, and Apply changes
  that brings the new one.

## Not here

| What | Where |
|---|---|
| "Needs attention", counts on tabs, email when a site goes down, a check from outside | Second package |
| An app that dies every half minute and looks alive in between | Second package, with the check from outside |
| The last backup on Overview | Second package, together with one list for apps and databases |
| "Full in 19 days", "310 of 512 MB" | Needs a disk limit first, and a limit of an app's own; both are decisions of their own |
| A domain, a mailbox or a bucket in "+ New service" | Left as approved on 24 December: only services are there |
| Log and size of a database, asking before a rollback | Fourth package |

## Order

Three parts on one branch, each useful alone: states and the line under the name, then the buttons and waiting
variables, then use and the small things. One pull request; merging and deploying each need the owner's yes.
