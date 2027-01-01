---
type: decision
status: accepted
tags:
- adr
links:
- 0022-the-panel-counts-visitors-itself
created: '2027-01-01T00:00:00'
updated: '2027-01-01T00:00:00'
rules:
- id: tetra-analytics-sums
  description: A finished day is added up once, from all its page views, in app/modules/analytics/summing.py. Delete page
    views by whole days only, so that no day is added up again from what is left of it.
  severity: warn
- id: tetra-analytics-open-data
  description: Countries and robots come from the files in app/modules/analytics/open_data. Never ask a service on the
    network whose address it is. DB-IP's name stays under every list of countries.
  severity: warn
---

# ADR 0034: Analytics stays with the log, and keeps sums for a year

## Context
Analytics showed four numbers for 90 days. The owner asked for a deeper view of the whole platform, with an open-source
program if one fits. Umami, Plausible and Rybbit need a script on every site, which ADR 0022 ruled out, and a database
or more beside the panel's. Matomo can read logs, but is a large PHP application with accounts of its own. GoAccess makes
one report and knows no teams.

## Decision
We keep counting from the router's log and take open data instead of a program: DB-IP Lite for countries and
crawler-user-agents for robots, both as files in the repository.

A log line now also gives the country, the kind of device, the robot's name and how long the answer took. Every night the
finished days are added up: visitors, views, visits, and how often each page, source, country, device, robot and failed
address was there. Single page views go after 90 days, the sums after a year.

One report answers for the console, its file, `tetra` and AI apps, for all of a team's apps, a project or an app. Changes
are in percent against the time as long before, without the running hour or day.

The console draws it with shadcn/ui's elements, its chart with Recharts, which only these pages load.

## Consequences
A million page views over 90 days take under a second on SQLite once added up. Narrowed down to a country or a
page they are read one by one, which takes far longer there, goes back 90 days, and leaves out requests, robots and speed,
because those aren't known of a visitor.

The files for countries and robots age. Renewing them is a step by hand (`docs/OPERATIONS.md`).

Of each part only the 200 most frequent names of a day stay; the rest is counted as "Other". How fast a site answers is known in five steps, not in
milliseconds.
