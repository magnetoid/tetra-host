# Analytics built into the panel

Status: approved by the owner on 2026-12-23 and built. ADR 0022 has the decision in short.

## Why

Visitors are counted by Umami, a separate service with its own database and sign-in. When it doesn't run, the Analytics tab is empty although the panel works. The owner, 2026-12-23: analytics must work as an internal part of the panel, with Umami's code or new. There is also no page that shows all projects.

## Goals

- Counting works when the panel works. Nothing else to install, start or sign in to.
- The Analytics tab and the Visitors card stay as they are. A new page, Analytics in the menu, shows all projects.
- No cookies, and no address of a visitor is ever stored.
- Counting never slows a site down, and never breaks it when the panel is down.

Not goals: following one person across days or sites, recordings, sales funnels, and own events (later, if asked).

## Approaches

| | How | Good | Bad |
|---|---|---|---|
| **A. Our own, small (chosen)** | A script and three tables in the `analytics` plugin | Part of the panel, its backups and its tests. We need five numbers and two lists | We look after the counting rules |
| B. Umami's code (MIT) | Take over its application | Many reports | A whole second application in another language, with its own database, users and updates |
| C. Reading the router's log | Count requests, no script | Nothing to add to a site | Counts robots, and misses apps that don't go through our router |

## How it works

1. Each app has a counting id. Its Analytics tab shows one line for the site's pages, as today:
   `<script defer src="https://PANEL/static/count.js" data-app="ID"></script>`
2. The script sends the page's path and where the visitor came from, also when a page changes without loading. It respects "Do Not Track".
3. `POST /api/count` answers at once. The views wait in memory and are saved together every 5 seconds, so a busy site doesn't hold the panel's database.
4. A visitor is a mix of address, browser, app and a secret that changes each day and is then forgotten. The same person counts once a day, and can't be found again later. A visit ends after 30 minutes without a page.
5. Kept for 90 days, the longest period on the page. Older rows are deleted every night.

**What is refused:** an unknown id, a page of another site than the app's own addresses, known robots, more than 60 views a minute from one address, and anything over 2 KB. Always the same empty answer, so nothing can be learned from it.

**Paths** are kept without what follows `?` or `#`, because that can hold names and keys.

## The Analytics page

```
Analytics                              24 hours  [7 days]  30 days  90 days

  Visitors 1,284     Page views 4,102

  Shop                                             ▁▃▅▂▆▇▅
  855 visitors, added up from its 2 apps
    App                          Visitors   Page views
    web   shop.example                790        2,610
    blog  blog.shop.example            65          206

  Field Notes                                      ▁▁▁▁▁▁▁
  0 visitors
    field-notes   Not counted yet. Open it for the line to add to its pages.
```

A project may hold several services, each deployed on its own. The page adds them up per project and lists each app under it; each project shows its sum above its apps. Only apps in production are listed. A click opens the project's Analytics tab at that app. Somebody who opened two apps of a project counts once in each, and so twice in the project's sum; the page says "added up from its 2 apps".

## Where it goes

- **Tables:** `analytics_sites` (id, team, app) `page_views` (site, time, path, from, visitor) and `analytics_secret` (the day's secret, one row). An Alembic migration. Visits are worked out when the numbers are read.
- **API:** `GET /console/analytics?period=` is new. The project's endpoints and `/apps/{project}/analytics` keep their answers.
- **CLI and AI agents:** `tetra analytics` without an app lists all apps, and a reading tool does the same.
- **Off means off:** with the plugin off for everybody or for the team, nothing is counted or shown.
- **An app that is removed** takes its numbers with it.

## Umami

The panel stops using it and `UMAMI_*` go from the settings. A server's Umami and its data stay as they are until its owner removes them. Old numbers aren't brought over. Sites with Umami's line need the new one.

## Checking it

- Tests for each rule above, above all: no address is stored, another team sees nothing, and 1,000 views at once don't lock the database.
- In a browser: a page with the script, then its view in the panel.
- After the deploy, with the owner's yes: the line on one real site.
