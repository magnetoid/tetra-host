---
type: decision
status: accepted
tags:
- adr
links:
- 0019-team-project-environment-service-hierarchy-domains-are-account-level
- 0024-every-service-has-its-own-page
created: '2026-12-25T00:00:00'
updated: '2026-12-25T00:00:00'
rules:
- id: tetra-map-shows-what-the-list-shows
  description: A project's map and its list show the same services from the same source (`overview_services` for
    plugins). Nothing can be done only on the map, and every card, arrow and action has words for people who don't
    see it.
  severity: warn
---

# ADR 0025: A project is a map of its services

## Context
A project holds several apps, databases, mail and storage. The list says how each is, but not what uses what. The
owner asked for a canvas as Railway has it: the services as cards, with arrows, and a service's pages beside them.

## Decision
Overview can be a list or a map. On the map each service is a card with its state, its address and the data it keeps. An arrow means
that an app's variables refer to another service (`${{service.field}}`, ADR 0019); it is read from the variables and
never drawn by hand. Where the cards are is kept for each environment, in `map_places`, and is the same for the whole
team. Owners and admins move cards; members only look. A card nobody moved is placed by the map itself, and stays
where it is shown once somebody moves another one.

A click opens the service's own pages in a panel beside the map (`?open=app:web&tab=logs`). The panel draws the same
screens as `/projects/{project}/apps/{app}`, which stay the address of the page; links inside are led back to the
panel in one place.

The list is what Overview opens with, as the owner decided on 25 December 2026. The map is one click away, and this
browser remembers the choice.

`@xyflow/react` (React Flow, MIT) draws the ground, dragging and zooming. It is loaded only on this page, and its
version is exact in `package.json`, because the cards and arrows lean on its internals.

## Consequences
`GET /console/projects/{slug}/map`, `PUT` and `DELETE …/map/places`, `tetra project map` and the AI tool
`project_map` say the same as the page. A plugin whose services belong on the map sets `onMap` in its
`overview_services` source.

Groups, undo, drawing a connection, changes that wait for a deploy, and seeing who else is there are later steps of
`docs/superpowers/specs/2026-12-25-project-map-design.md`.
