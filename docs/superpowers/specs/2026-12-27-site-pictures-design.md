# Site pictures and pages that stay current: design

Status: approved by the owner on 2026-12-27.

## What and why

The owner asked for "visual preview and live refresh in dashboard on projects and with deployments or services". People
recognise a site by how it looks, not by its name, and they want to see that a deployment did what they meant. The
console shows neither, and most of its pages stand still unless something is being deployed.

**Goals**

- A picture of each site on Projects, on the app's own page (which also opens beside the project's map) and beside each
  deployment.
- Those pages show what is true now, without anybody pressing reload.
- A page made by a stranger can't use the picture taking to reach the server, other apps or private networks.

**Not in this version:** pictures of phones, of other pages than the first, of preview environments and of sites that
need signing in; pictures on the map's cards, which have room for 48 by 30 dots; comparing two pictures; closing cookie
banners; the site itself inside a frame.

**It has failed if** a team sees another's picture, an error page is shown as the site, taking pictures slows the server
down, a deployment waits for or fails because of a picture, or visitor numbers grow because of it.

## Approaches

| | Trade-off |
|---|---|
| **A. The panel takes a picture after a deployment (chosen by the owner)** | Real picture, history by version, no work when a page opens. Needs a browser on the server, about 700 MB |
| B. The live site in a small frame | Nothing to install. Many sites forbid frames, it is slow, and each look at the console is a visit |
| C. The picture a site gives to social networks | Light. Many sites have none, and it doesn't show what was deployed |

How A is built:

| Question | Chosen | Why not the others |
|---|---|---|
| Which browser | `chromedp/headless-shell` (Chromium, built daily, 236 MB to download), with fonts and `iptables` added by a small Dockerfile of ours | Playwright's image is 1 GB and advises against strangers' sites; browserless has a licence that doesn't suit a hosting service; `alpine-chrome` holds a browser from 2024 |
| How it is told what to do | The panel speaks the browser's own protocol over the container's input and output | The command line can't tell a 404 from a good page. An open port or a second program isn't needed |
| How it is closed in | A helper container sets firewall rules, and the browser joins its network | A proxy needs Docker 28 to be safe, and doesn't limit ports. Rules on the server itself need root and touch everything else |
| Where pictures are | In the panel's database, 5 for each app, at most 150 KB each | Files need their own tidying, and could outlive the app or the team they belong to |

## Part 1: pages that stay current

The map already reads itself again every 30 seconds, every 3 while something is being deployed, not at all while the
window is hidden, and at once when it is shown again. Projects and Deployments do so only while something runs, and the
other pages never. Projects, a project's Overview, Deployments and the first page of an app or database now do what the
map does, through one hook, `useStaysCurrent(deploying)`. A service's page that is open beside the map leaves it to the
map. Settings and forms don't: they change only when somebody changes them. What a person has typed, opened or scrolled
to stays as it is.

This part needs nothing on the server and is built first, as a change of its own.

## Part 2: taking a picture

**A new plugin, `pictures`,** "Site pictures", in `app/modules/pictures/`. Off for a team means no new pictures and none
shown. The core knows it in two places: the scheduler, which calls every plugin's round by name today, and the one that
tells the pages which picture is whose.

**Setting up.** Nothing happens until a platform admin presses "Set up" on Platform admin, Site pictures, which says
that it needs about 1 GB. That answers at once and goes on in the background: the panel builds the image and tries it on
the console's own public address, with the same rules as any other site. Only when that works do pictures begin. The
page says what it is doing, what failed, and when the browser was last renewed. It refuses when less than
`BACKUP_KEEP_FREE_GB` would be left on the disk.

**When.** The scheduler looks every minute for apps whose live version has no picture yet, so a deployment never waits,
and a restart of the panel loses nothing. This covers deployments, rollbacks, installs and imports alike, without a
change in any of them. The work runs beside the scheduler's loop, so backups and counting don't wait either. Previews,
stopped apps and apps without an address are left out. An app is taken at the earliest 20 seconds after it went live,
one at a time for the whole server, the one that went live last first. If a newer version went live meanwhile, the
picture is thrown away.

The picture of the live version is taken again when the app gets another address, and once a week at night: a template
starts with its setup page, and nothing deploys it again.

When a site doesn't answer or fails, it is tried again after 2 and after 15 minutes. Then the reason stays until one of
the above or until somebody presses "Take again", which one app can have once a minute. A good picture is only replaced
by another good one of the same version, never lost to a failure.

**What.** The app's own address, as visitors open it: the first of its own domains that is `live` in
`app/modules/domains/state.py`, else the one the panel gave it. A domain that is proven but still leads to the old host
would give the old site's picture. The panel itself still never opens an address, only the closed-in browser does. A
window of 1280 by 800; saved at half that size as a JPEG. It waits for the page, then for its fonts, then two seconds,
and 40 seconds is the end of everything. Pictures that load when scrolled to are loaded at once.

| What happened | What is kept and shown |
|---|---|
| An answer below 400, ending at the same site | The picture |
| 401 | No picture: "This site asks for a sign-in" |
| It moved to another site, also by a script | "This address leads to another site (example.com)" |
| 403 or 429 | "This site didn't let the panel in" (often protection against robots, such as Cloudflare's) |
| Any other 400 or 500 | "This site answered with an error (502)" |
| No answer, a bad certificate, too slow | "This site didn't answer" / "...has no valid certificate" / "...took too long" |

With `www.` and without it is the same site, and so are the app's other domains. The last good picture stays on Projects
with its date; the failed version itself never shows an older version's picture as its own. A sign-in page
of the app itself, answered with 200, is a picture like any other.

**Being recognised.** The browser calls itself `TetraPictureBot/1.0` after its usual name. Analytics already counts such
visitors as robots, so page views and visitors don't change; requests do, by one page and its files. Counters in the
page itself, such as Google Analytics, may count a visit for each picture, and the help text says so. Each app has a
switch, "Take pictures of this site", in its settings.

## Closing the browser in

The page is a stranger's program. Each picture gets two new containers with a fixed label, `--rm` and no restart. They end
by themselves (the browser after 60 seconds, the helper after 90), so a stopped panel leaves nothing running. The panel
removes them by name, and clears labelled leftovers when it starts and before each picture.

1. **The helper** runs our image on Docker's default bridge as root with only `NET_ADMIN`, and with IPv6 off by `--sysctl`.
   It sets `DROP` for all three chains of both `iptables` and `ip6tables` first. Then, for IPv4 only and in this order: answers
   to what was asked, in and out; UDP and TCP 53 to the name servers in its own `resolv.conf`; refusal of 0/8, 10/8,
   100.64/10, 127/8, 169.254/16, 172.16/12, 192.0.0/24, 192.168/16, 198.18/15 and 224/3; TCP 80 and 443 to the rest. It says
   "ready" only after reading both sets of rules back; anything else means no picture.
2. **The browser** joins that network with `--network container:`, so it can't change the rules. It is nobody (not root),
   without any capability (`--cap-drop ALL`), `no-new-privileges`, a disk that can't be written except 256 MB of `/tmp` in
   memory, 512 MB of shared memory, 1 GB of memory without swap, 1 processor, 256 processes and threads. The trial says
   whether these numbers are right. No folder, no secret and no Docker socket is given to either container.
3. **The browser's own sandbox stays on.** Docker's usual rules for system calls stop it, so the panel ships its own
   profile: Docker's default, with `clone`, `unshare`, `setns` and `chroot` allowed. If the sandbox can't start, there is
   no picture; it never runs with `--no-sandbox`.

Because every connection is checked by address when it is made, a name that changes its address, a redirect, WebRTC or a
script asking for `169.254.169.254` meets the same wall.

What comes back is a stranger's too. A message over 4 MB, or 32 MB in all, ends the picture with "This site is too heavy
for a picture". Only a real JPEG of the expected width and height is saved; over 150 KB it is asked for once more in
lower quality, then given up with the same words. It is sent with its fixed type, `nosniff`, and `Cache-Control:
private`.

**What this doesn't stop:** the browser can open any public website, as every app on the server can. A public site that
trusts this server's address would trust the browser too. And a hole in the server's kernel or in Docker itself is a way
out of any container. The sandbox needs system calls that Docker usually keeps shut, and Docker 26.1 has had no fixes
since February 2025, which is why updating Docker comes before pictures of other people's sites (see the end).

**Keeping the browser new.** A browser is only as safe as it is new, so once a week, at night, the panel builds the image
again from the newest stable version, tries it the same way, and only then uses it and deletes the old one. If that has
failed for 30 days, pictures stop and the page says why.

## Data

All in the next free migration:

- `site_pictures`, one row for a deployment: `id`, `tenant_id`, `project` (stack name), `deployment_id`, `address`, `reason` (of
  the last try, empty when it was good), `tries`, `next_try_at`, `taken_at`, `width`, `height`, `image` (bytes, empty until
  there is a good one, never read in lists).
- `site_picture_apps` (`tenant_id`, `project`, `off`): the switch of each app.
- `picture_browser`, one row: the image in use, its state, when it was renewed, and what failed last.

**A picture counts only while its deployment does.** Every question goes through the deployment, which must still be
there and not be marked as removed. That already happens when an app is removed (also when its data is kept), when a new
app takes over its name and when an import is rolled back, so the core needs nothing new for it. Every night the rows
that no longer count are deleted, and of each app all but the 5 newest good ones and the live version's.

## How it reaches the pages

- `app/services/site_pictures.py` is where a plugin may say which picture belongs to which deployment and app, as
  `removals.py` does for removal. `ServiceOut`, `ProjectSummaryOut` and `DeploymentOut` get `picture`: `state` (`none`, `waiting`,
  `ready` or `failed`), `id`, `taken_at` and `note`. `none` is for everything that will have no picture: the plugin is off or
  not set up, the app's switch is off, or the version was replaced before its turn. `waiting` is only for a live version.
- The projects on a platform admin's page of an account come without pictures: they are another team's.
- `GET /api/v1/pictures/{id}` answers the JPEG, 404 for another team's. `POST /api/v1/console/projects/{slug}/apps/{app}/picture`
  takes it again; it needs the same right as a deployment. `GET` and `POST /api/v1/admin/pictures` are for setting up.
- The console passes the picture on by a route of its own, like the audit log's file, since its proxy handles JSON only.
- `tetra project picture SLUG APP [--save FILE] [--again]`. For AI apps it follows with approvals, where they can see the
  picture itself.

**On the pages** (the shape is always 16 to 10, so nothing jumps when a picture arrives):

```
Projects                                                    Deployments
┌────────┐ ● Shop                 ▁▂▇▇  Fix the basket      ┌──────┐ ● Fix the basket
│ picture│   shop.example.com           Live since 27 Dec   │      │   Live, 27 Dec 14:02
└────────┘                                                  └──────┘
                                                            ┌──────┐ ○ New header
App's page, Overview                                        │      │   26 Dec 09:10
┌──────────────────┐ Taken 27 Dec 14:03                     └──────┘
│     picture      │ Take again
└──────────────────┘
```

- A project shows the picture of its main app. Databases, and apps without an address, look as they do now.
- With `none` there is no frame at all, so a panel without this plugin looks as it does today. On Projects the names stay in
  line when one project of the team has a picture.
- With `waiting` the frame says "Picture is on its way". With `failed` it is empty; the reason is on the app's page and in
  the deployment.
- A click on the picture on the app's page opens the site. Elsewhere it does what the row does.
- For a screen reader it is "How shop.example.com looked on 27 December". On a phone it is smaller, but there.

## How it is checked

- Tests without Docker: what is due and in which order, tries, each row of the table of answers, the checks of the JPEG,
  teams kept apart in every endpoint, removal in each of its ways, a name used again, the 5 newest, plugin off, a panel that
  stopped in the middle, and the exact commands of both containers.
- One test with Docker, run on GitHub, where there is Docker: a page that tries the bridge's gateway, another container,
  `169.254.169.254`, IPv6, UDP, port 22 of a public address and a name that points to `127.0.0.1`. None may be reached, and a
  public page must be.
- **Before Part 2 is built, a trial on the owner's server, with its own yes:** the same test there, that a site on this
  very server can be opened through its public address, that the sandbox starts, and how much time, memory and disk one
  picture takes. If the sandbox or the rules don't work there, Part 2 stops and the owner hears it.

## Order

1. Part 1. Own pull request.
2. Docker's update, then the trial on the server.
3. Taking and keeping pictures, setting up, CLI. Nothing visible for teams yet.
4. The pictures on the pages, in both the sample and the real backend, light, dark, phone. Pull request with 3.

## Calls made here that the owner can turn around

- Nothing starts by itself: the browser is installed only after "Set up".
- **Docker is updated first.** The server's version is out of support. The update restarts every site and the mail on it for a
  few minutes, so it needs a time and a yes of its own. Without it, pictures work, with a greater risk from a
  stranger's page.
- One visit a week by the panel's robot to every site, also to those that nobody deploys.
- 5 pictures for an app; half size (640 by 400).
- The panel says it is a robot, at the price that some protected sites refuse it.
- The owner's server is 91% full. The browser fits (38 GB are free), but the disk needs tidying anyway, with its own yes.
