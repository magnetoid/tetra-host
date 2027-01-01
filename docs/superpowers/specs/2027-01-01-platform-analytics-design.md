# Analytics of the whole platform

Status: approved on 1 January 2027. Sums are kept for a year. The pages use shadcn/ui elements, as the owner asked.

## Why

Analytics counts from the router's log, without a script on anybody's site. That stays. What is missing:

1. **Most sites aren't seen.** Only apps behind the panel's router are counted. Sites that the web server in front
   serves by itself, or passes to something else, are in no number. On a server that is being moved over, that is most
   of them, so the page looks empty while the server is busy.
2. **The page for everything only adds up.** Three totals and a list. No graph, no comparison with the time before, no
   pages, sources, countries or devices, and nothing that says what needs a look.
3. **Nobody sees the platform.** A platform admin sees their own team, not which account or site takes the traffic.
4. **What is known isn't shown.** The log says how long each answer took and which robot asked. Neither is read.

**It works when** a platform admin sees in ten seconds which sites have the most visitors, which one fails or got slow,
and what is robots, for every site on the server.

## Approaches

| | For | Against |
|---|---|---|
| **Our counting, with open data added** (recommended) | No script, sees every request and robot, knows accounts and projects, nothing new to run | We write the pages |
| Umami (MIT) | Good pages, small: Node.js and PostgreSQL | Counts with a script on the site. Knows nothing of our accounts and projects. Sees no robots, errors or speed |
| Matomo with log import (GPL) | Reads logs, very complete | A big PHP application with MySQL beside the panel, a second place for accounts |
| GoAccess (MIT) | Reads the web server's logs, fast | One report for whoever may open it. No accounts, no project, no way to ask it for one number |
| Plausible CE, Rybbit | Nice pages | A script, and ClickHouse to run |

What we take from others is the part that is work to keep right:

- **Countries:** DB-IP Lite, a file that is renewed monthly (CC BY 4.0, named on the page). Looked up on the server
  while a line is read. The address is thrown away as today; only the country stays.
- **Robots by name:** the `crawler-user-agents` list. It tells search engines, AI robots, monitors and the rest apart.
- Both licences are read at the source before either goes in. A file of each comes with the panel, so nothing depends
  on a download.

## What people see

**Analytics** (the team's, as today in the menu)

```
Analytics                                  [ 24 hours | 7 days | 30 days | 90 days ]
Visitors 12,480 +8%   Page views 31,002 +3%   Requests 1.2 M   Failed 0.2%   Typical answer 140 ms

[ graph: this period, and the one before as a thin line ]

Needs a look      shop: 3% of answers failed since 14:00      blog: twice as slow as last week

Projects | Pages | Sources | Countries | Devices | Robots
```

- Every number says how it changed against the period before. Unknown is said, never shown as 0.
- A click on a project, country or source narrows everything on the page to it. The address holds the choice.
- The page of one app gets the same parts, speed and the failed addresses among them.
- "Now": visitors in the last five minutes.
- Download as CSV.

**Platform admin, Analytics** (platform admins only)

- All accounts together, then by account and by site, with the same parts.
- **Sites without a project:** those that the web server serves and the panel doesn't know. Seen only here, until
  their domain is added to a project; then its team sees them from that day on.
- How full the counting itself is: when it last read, what it couldn't read.

The same in `tetra analytics` (`--platform` for platform admins) and, for a team's own numbers, in the AI tools.

## How it works

- **A second source beside the router's log:** the web server's access logs, as files, read only and remembered by
  place, also over the nightly rotation. Off unless the server's settings name the folder. Lines go through the same
  counting. They don't say what kind of answer it was, so a page is told by its address and status; the page says that
  these numbers are a little less exact.
- **Nothing counts twice:** a site that the router counts is left out of the web server's.
- **Sums instead of reading every visit again.** Each hour is added up by site for pages, sources, countries, devices,
  robots and speed, the 200 largest of each and the rest together. Visits stay one by one for the days they are
  needed for visitors. A year of sums is then small, and a page for all accounts opens quickly.
- **Speed** is kept in steps (under 100 ms, 300 ms, 1 s, 3 s, more), from which the typical and the slow answer are told.
- **Privacy as today:** no address, no cookie, a visitor is known for one day only, "Do not track" is respected.
- All of it stays in the `analytics` plugin. New tables come with a migration.

**It must never** show a team another team's site, keep a visitor's address, slow the sites down, or stop the scheduler
when a log is huge or broken: at most 50 MB is read in one go, and the rest the minute after.

## Order

Each step is a pull request of its own, and each deployment needs the owner's yes.

1. **More from the log we read:** countries, devices, robots by name, speed, hourly sums. The new Analytics page and
   the new parts of an app's page.
2. **Every site on the server:** the web server's logs, and Platform admin, Analytics. A trial that only reads, on the
   server, comes first.
3. **Needs a look,** with email when something fails or slows down, through the messages that the panel already sends.

Searching single requests is step 3 of the logs design and isn't repeated here.

## Checks

- Two teams, a site each: neither sees the other's, in the console, `tetra` or an AI app.
- The same lines read twice, a log rotated between two reads, a line cut in half: nothing twice, nothing lost.
- The numbers of one day against GoAccess on the same file, robots left out. What differs is explained in the docs.
- A million requests in a day: the page for everything answers in under a second on the live panel's SQLite version.

## What the owner decided

1. This approach, and the order.
2. Sums are kept for a year. Single visits stay for at most 90 days, as before.
3. The new pages are built from shadcn/ui: cards, charts, tabs, tables, badges and menus.
