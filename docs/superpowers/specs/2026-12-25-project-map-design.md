# A project as a map

Status: approved on 25 December 2026. What reading the code changed afterwards is under "Changed after approval".

## Changed after approval

- **The list comes first**, on every screen size, as the owner asked on 25 December. The map is one click away and remembered. It goes from edge to edge, with its buttons floating over it.

- **Sizes of data wait.** Nothing measures volumes today; measuring starts a container that reads the whole disk area, too much for a page that looks again by itself. Step 1 shows the names. Sizes come when something measures them in the background.
- **A new environment starts with a map that arranges itself.** There is no making one environment from another here, so there are no places to take over.
- **"Tidy up" forgets the saved places** for the whole team, with "Undo" in the message that follows, because undo itself is step 2.
- **The map's own question** answers only what the project's details don't: problems, data, arrows and places. The page has the services already, and asking Docker twice would slow it down.

## Why

The owner wants what Railway has: open a project and see it, one canvas with every service, how each is doing and what is connected to what. Our Overview is a list. It says what there is, not how it fits together. The service pages design of 24 December left a map out on purpose; this one adds it on top of what was built then.

It works when somebody who has never seen the project can say after ten seconds what it is made of, what depends on what and what is broken, and can do everything a service allows without leaving the map.

## What Railway's canvas has

From its docs, screenshots and changelog, read on 25 December 2026. Not tried by hand behind a sign-in, so small details may differ.

| | On Railway | Tetra today | Here |
|---|---|---|---|
| Service card: icon, name, address, state, when and from where | yes | the same facts, in a row | step 1 |
| What failed, on the card: "Build failed", "Crashed" | since December 2025 | only on the app's page | step 1 |
| Volume under its service's card | yes | in the app's settings | step 1 |
| Dashed arrows from variables that refer to another service | yes, can be hidden | references exist, nothing shows them | step 1 |
| Dotted ground, move, zoom, fit, tidy up | yes | no | step 1 |
| Places shared by the team, separate for each environment | yes | no | step 1 |
| Right click on the ground: add; on a card: its actions | yes | menus exist | step 1 |
| "+ Create" at the top right | yes | "+ New service" | step 1 |
| Panel with the service's tabs beside the map, Escape closes it | yes | own pages | step 1 |
| Activity on the map | yes | a tab | step 1 |
| Environment switcher | yes | yes | stays |
| Groups, also collapsed, inside one another, with what is wrong inside | yes | no | step 2 |
| Undo and redo of places | yes | no | step 2 |
| Arrows shaped by hand | since January 2026 | no | step 2 |
| Changes that wait, seen together, thrown away or deployed at once | yes | they count from the next deploy, unseen | step 3 |
| Who else is looking | pictures of people | no | step 4 |
| Live traffic along the lines | since February 2026 | nothing measures it | step 4 |
| Chat with the canvas | since February 2026 | stage 6 of the plan | not here |
| Compose file dropped on the map | yes | left out for safety | not here |
| Sleeping services, replicas, regions | yes | the engine has none | not here |

"Identical" is about what it does and how it feels to use. Icons, colors, texts and the look are ours.

## What people see

```
Shop      Production v                                   Visit site   + New service
Overview   Activity   Analytics   DNS   Mail   Storage   Security   Settings
+----------------------------------------------------------------------------------+
| [Map|List]                                                         [Activity  v] |
| [+]      . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . . |
| [-]    +------------------------+          +------------------------+            |
| [fit]  | N  website             |  . . . > | P  main-db             |            |
| [tidy] |    shop.example        |          |    Postgres 17         |            |
| [~]    | ● Live since 24 Dec    |          | ● Running              |            |
|        +------------------------+          +------------------------+            |
|          uploads, 1.2 GB        |            Data, 640 MB           |            |
|          +----------------------+            +----------------------+            |
|        +------------------------+          +------------------------+            |
|        | G  worker              |          | S  supabase, 7 parts   |            |
|        | ● Build failed         |          | ● Running              |            |
|        +------------------------+          +------------------------+            |
+----------------------------------------------------------------------------------+
```

- **Overview opens as the map**, as wide as the window and as tall as fits. A switch leads to today's list and is remembered in the browser. On a phone the list comes first and the map is one tap away. The cards of plugins (visitors, uptime, log lines) stay under it.
- **A card** has an icon for what it is, its name, address, and one line with the state: "Live since 24 Dec", "Deploying now" with movement, "Build failed", "Stopped", "Not live yet", "Unknown". What failed is in words, not only in color, and leads to that log.
- **Its data** hangs under the card, by name.
- **An arrow** goes from the app to the database whose details it uses. Pointing at it says which variables, such as "DATABASE_URL". A button hides the arrows.
- **Clicking a card** opens a panel at the right with the service's tabs, the same as on its page, and "Open the page". The map moves so that the card stays in sight. Escape closes it. The address changes, so a link leads a colleague to the same place.
- **Right click**, or the card's menu: Open, Visit, See logs, Deploy, Restart, Stop, Remove, with the questions they ask today. On the ground: what "+ New service" has, and "Tidy up". What is added there gets that place.
- **Places** are kept by themselves for everybody in the team, for each environment apart.  Members see the map and can't move what is on it.
- **New services** go to a free place, never on top of others. Until somebody moves something, the map arranges itself: apps left, what they use right.
- **Mail and file storage** are cards too, in production, from their plugins, without arrows. DNS stays a tab: it is about domains, not about services.
- The map looks again every 3 seconds while something is being deployed and every 30 otherwise, only while its window is in front.

### Step 2, order in big projects

- **Groups**: select several cards and choose "Group". A group has a name and a color, can be inside another, and collapses into one card that says how many run and what is wrong. Clicking that opens a map of the group alone.
- **An app of several containers**, such as Supabase, opens the same way and shows its parts with their states and what starts after what.
- **Connecting**: pull a line from an app to a database and choose the variable's name. It does what "Use in an app" does today, and says that it counts from the next deploy. Only apps from Git can be connected, so only they have the handle.
- Undo and redo of places and groups. Arrows can be shaped with points.

### Step 3, changes that wait

Variables and settings already count from the next deploy, but nobody sees which wait. A bar on the map says "3 changes wait", the cards they are about are marked, and "See them" shows old and new, with secrets as "changed" only. Each can be thrown away, or all deployed at once with a note for Activity. This needs the values of the last deploy to be kept, encrypted as variables are, so it gets its own plan.

### Step 4, together and live

Pictures of the people who have the map open, and lines that move with the traffic between services. Measuring that traffic needs a part on the server that reads the network's counters. It gets a design of its own, and is a place where Go fits.

## How it works

**One question for the map.** `GET /api/v1/console/projects/{slug}/map?env=` answers `{problems, data, dataNote, arrows, places}` beside the services that the project's details have. A problem names the service, what failed and the deployment it is about. An arrow has both services and the names of variables, never values. Arrows come from the references that are in the app's variables now (`app/modules/workspaces/references.py`), so secrets are read on the server and stay there. A database that is linked by a copied address has no arrow, and the empty hint says why.

**Data** is read with one question to Docker for the whole server, not one for each app. When Docker keeps silent, the map comes without it and says so.

**Places** are in a new table `map_places` (environment, card, x, y), saved half a second after a card is let go: `PUT …/map/places` with only the cards that moved, so that two people arranging at once don't undo each other. Owners and admins may. A card whose service is gone is forgotten with it. Step 2 adds `map_groups` and points of arrows.

**Plugins add cards** as they add rows to the list today. The manifest's `overview_services` stays the one place that says so; each plugin declares there what to read and how it becomes rows, and both the list and the map use that, so the two can't differ. No file outside `src/plugins` imports a plugin.

**The panel** is the app's or database's own screens, made on the server, at `…/overview?open=website&tab=variables`. Links inside that lead to another tab of the same service stay in the panel.

**In the CLI** `tetra project map SLUG` prints cards and arrows as text, and AI apps get the tool `project_map`, which only looks. Moving cards is only for eyes, so neither has it.

**For everybody.** Cards are in the order of reading and reached with Tab; arrow keys go to the nearest card, Enter opens, the menu key shows the menu, and with "Move" in the menu the arrow keys move it. A screen reader hears "website, app, live since 24 December, uses main-db". The list has everything the map has. Who asked for less motion sees still lines.

## Approaches

| | For | Against |
|---|---|---|
| **React Flow** (`@xyflow/react`, MIT), only on this page (chosen) | Moving, zooming, touch, selecting and lines are solved and tested by many | One more dependency, loaded only with the map |
| Drawing it ourselves | No dependency | Weeks of work on zooming and touch before the first useful card |
| A picture without moving anything | Quick | Not what was asked, and useless above ten services |

The arranging is ours: apps in one column, what they use in the next, is about a hundred lines and needs no library.

**The map as Overview or as a tab.** Chosen: Overview. Railway's opens first too, and a separate tab would leave two pages that answer the same question.

## Order

Each step is a pull request of its own and useful alone. Step 1 is the biggest and has everything that makes it feel like Railway's. The sign-in limits and the AI apps' sign-in don't touch the same files, except the CLI and the list of tools.

## Done when, for step 1

- A project with an app, a worker and a database shows three cards and the arrow, after a reload and for a colleague in the same places.
- A failed build says so on its card, and a click leads to its log.
- 100 cards move smoothly, and the map's code isn't loaded on other pages.
- Someone from another team gets 404 for the map and its places, and no answer holds a variable's value.
- Everything can be done with the keyboard, and the accessibility check passes light and dark.
