---
type: decision
status: accepted
tags:
- adr
links:
- 0011-analytics-stack-umami-for-tenant-web-analytics-own-docker-stats-for-compute-clickhouse-product-analytics-deferred
- 0020-plugins-declare-the-panel-and-are-switched-per-platform-and-team
created: '2026-12-23T00:00:00'
updated: '2026-12-24T00:00:00'
rules:
- id: tetra-analytics-built-in
  description: Requests and visitors are counted by the analytics plugin itself, from the router's log
    (app/modules/analytics/counting.py). Don't bring back a separate analytics service or a script that sites
    must add to their pages, and don't add Matomo or third-party SaaS analytics.
  severity: warn
- id: tetra-analytics-no-person
  description: Never store a visitor's address or browser in the database, or what follows ? or # in an address anywhere,
    the router's log included. A
    visitor is a hash with a secret of the day that is overwritten the next day.
  severity: warn
---

# ADR 0022: The panel counts visitors itself

## Context
ADR 0011 chose Umami, a separate service with its own database and sign-in. When it doesn't run, Analytics is empty although the panel works. The owner asked for analytics as an internal part of the panel, with Umami's code or new.

A first version, of 2026-12-23, had a script (`/static/count.js`) that each site had to add to its pages. Nobody counts until somebody edits the site, and it sees only what a browser runs. The owner asked for what the server saw instead, for Cloudflare's numbers where there are any, and for the line to go.

## Decision
The `analytics` plugin counts by itself, with code of our own, from the router's log. Labels on an app's address make the router (Caddy) write down each request, without what follows `?`. Once a minute the panel reads what is new with `docker logs`. How far it read is saved together with the numbers, so nothing counts twice or is lost over a restart.

All requests go into sums per hour: how many, from robots, failed and bytes. Pages that a person opened are also kept by themselves, for visitors, visits, top pages and where people came from. A page is a GET answered with HTML that isn't a part of another page, fetched ahead, or asked for by a robot or by a browser that asks not to be tracked.

Nothing in the database leads to a person. A visitor is a hash of address, browser, app and a secret that is overwritten every day. Visits aren't stored but worked out when the numbers are read: a visitor's pages with less than half an hour between them.

Cloudflare's numbers are shown beside ours, for own domains whose zone the team has. They aren't added up: Cloudflare counts whole domains and whole days, and what it answers from its own copies never reaches the router. They are asked for when somebody looks, and not stored.

Single page views are kept for 90 days. ADR 0034 adds sums that stay for a year.

## Consequences
This replaces what ADR 0011 says about web analytics. Its other parts (GlitchTip, compute stats, no ClickHouse) stand. `UMAMI_*` settings are gone.

Apps deployed before this count from their next deployment, because labels can't be changed on a running container. Apps that don't go through our router aren't counted.

Pages that a site changes without asking the server (single-page apps) count once, when they are opened. Robots that call themselves a browser count as visitors.

The router's log holds visitors' addresses and browsers, as any web server's does, until its 3 files of 10 MB are overwritten. If more than that is served in a minute, some isn't counted.

Somebody who comes on three days counts three times, because nobody can tell that it is the same person.

Visitors are worked out from single views each time. A site with millions of views in 90 days would need sums per day.
