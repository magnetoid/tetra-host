---
type: decision
status: accepted
tags:
- adr
links:
- 0034-analytics-from-the-log-with-sums-for-a-year
created: '2027-01-02T00:00:00'
updated: '2027-01-02T00:00:00'
rules:
- id: tetra-attacks-who-asked
  description: Who a request came from is decided in app/modules/crowdsec/lines.py. A header counts only when the one who
    could have written it is known, because whoever is found there may later be kept out.
  severity: error
- id: tetra-attacks-apart
  description: CrowdSec gets neither Docker nor a folder of the server, and sites never depend on it. It is reached only
    through app/modules/crowdsec/engine.py.
  severity: error
---

# ADR 0036: CrowdSec watches for attacks, apart from the sites

## Context
The owner asked for an open-source security program as a plugin, entirely separate and well integrated. CrowdSec
recognises attacks in logs and keeps its rules current. It is usually built into the web server or reads Docker's logs
through its socket, which would put it in the way of every site or give it control of the server.

## Decision
CrowdSec runs as a stack of its own. The panel sends it a few fields of each line of the router's log over HTTP, once
a minute, and asks what it found. Its own service is not connected, so no address leaves the server.

Each attack is kept in the panel's database with the app and the team it was aimed at, for 90 days. A team sees its own.
The first step only watches. Blocking, if it comes, is a step of its own with its own decision.

It is off until a platform admin starts it, because it needs memory and disk.

## Consequences
An attack shows up after a minute or two. Sites that don't go through the router aren't watched. Without CrowdSec's
shared list only what was seen here is known.
