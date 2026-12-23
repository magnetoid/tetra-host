---
type: decision
status: accepted
tags:
- adr
links:
- 0011-analytics-stack-umami-for-tenant-web-analytics-own-docker-stats-for-compute-clickhouse-product-analytics-deferred
- 0020-plugins-declare-the-panel-and-are-switched-per-platform-and-team
created: '2026-12-23T00:00:00'
updated: '2026-12-23T00:00:00'
rules:
- id: tetra-analytics-built-in
  description: Visitors are counted by the analytics plugin itself (app/modules/analytics/counting.py). Don't
    bring back a separate analytics service, and don't add Matomo or third-party SaaS analytics.
  severity: warn
- id: tetra-analytics-no-person
  description: Never store or log a visitor's address or browser, or what follows ? or # in an address. A
    visitor is a hash with a secret of the day that is overwritten the next day.
  severity: warn
---

# ADR 0022: The panel counts visitors itself

## Context
ADR 0011 chose Umami, a separate service with its own database and sign-in. When it doesn't run, Analytics is empty although the panel works. The owner asked for analytics as an internal part of the panel, with Umami's code or new.

## Decision
The `analytics` plugin counts by itself, with code of our own. Taking over Umami's application would have meant a second application in another language for five numbers and two lists. Reading the router's log would have counted robots, and missed apps that don't go through our router.

A site has one line in its head: `/static/count.js` with the app's id. It tells `POST /api/count` which page was opened. The answer is always the same and empty, so nobody learns from it what is counted. A view counts only when it comes from an address the app really opens at, not from a robot, and at most 60 times a minute from one address. Views wait in memory and are saved together every 5 seconds, so a busy site doesn't hold the panel's database.

Nothing leads to a person. There are no cookies. A visitor is a hash of address, browser, app and a secret that is overwritten every day. Visits aren't stored but worked out when the numbers are read: a visitor's pages with less than half an hour between them.

Everything is kept for 90 days, the longest period that can be shown.

## Consequences
This replaces what ADR 0011 says about web analytics. Its other parts (GlitchTip, compute stats, no ClickHouse) stand. `UMAMI_*` settings are gone. Sites with Umami's line need the new one, and old numbers aren't brought over.

Somebody who comes on three days counts three times, because nobody can tell that it is the same person.

A restart loses the views of the last seconds at most. With several backend processes each would keep its own limits, which is fine for counting, and the secret is shared through the database.

Numbers are worked out from single views each time. A site with millions of views in 90 days would need sums per day.
