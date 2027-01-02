---
type: decision
status: accepted
tags:
- adr
links:
- 0026-accounts-for-platform-admins-teams-for-their-people
created: '2027-01-02T00:00:00'
updated: '2027-01-02T00:00:00'
rules:
- id: tetra-reach-closed-by-default
  description: Every /api/v1 route is closed to people who were given only some projects, until it has a rule in
    app/services/reach.py. Never check a person's projects in a handler instead of giving the route a rule.
  severity: warn
- id: tetra-reach-in-answers
  description: A rule only lets somebody in. An endpoint that answers about more than one project, or with values and
    secrets, asks reach_of(request) what to leave out.
  severity: warn
---

# ADR 0038: People reach only what they were given

## Context
Everybody in an account saw all of it. An agency wants to let a customer look at one site, or somebody look after the
mail of one project, without showing them the rest.

## Decision
An owner chooses for each member: everything, as before, or only some projects. Of each project it is a look at it, its
mail, or both. Roles stay, and only members can be limited. Who was in an account already keeps everything.

One gate stands before every endpoint, where the panel finds out who is asking. It has a list of what somebody limited may
ask for, and about which project. What isn't on the list is refused, so a new endpoint shows them nothing until somebody
decides that it may. The same gate stands before API keys, AI apps, GraphQL and the old pages.

Looking changes nothing, and gives no value of a variable. Mail goes by the domain that is written down as the project's:
giving a project's mail writes it down.

Working on a project, which means deploying, waits until every project has a network of its own. Until then an app that
somebody deploys could reach the databases of the account's other projects.

## Consequences
A feature that forgets the list is missing for limited people, not open to them. The console's sample data refuses by the
same list, and a browser test walks through every page as somebody limited.

A webhook that deploys on a push belongs to nobody who can lose it, so the panel now keeps who set it up, and switches it
off when they are limited. The same goes for notices, which tell of every project. Of older ones it isn't known, and the
owner is told so.

The sums that Cloudflare keeps are of a whole zone. Who looks at one project sees them also when another project has an
address in the same zone.
